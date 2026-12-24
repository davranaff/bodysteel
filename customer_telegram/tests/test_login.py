"""Signing in to the site or the app through the customer bot, without a password."""
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from django.test import TestCase, override_settings
from django.utils import timezone

from customer_telegram.handlers import handle_update
from customer_telegram.login_models import TelegramLoginRequest
from customer_telegram.models import CustomerTelegramChat
from customer_telegram.tests.base import FakeTelegramApi, TELEGRAM_SETTINGS
from users.models import User


TELEGRAM_ID = 2001
PHONE = '+998901112233'


@override_settings(**TELEGRAM_SETTINGS)
class TelegramLoginTests(TestCase):
    def setUp(self):
        self.api = FakeTelegramApi()

    def test_new_shopper_gets_an_account_from_the_telegram_contact(self):
        receipt = self.start()
        self.assertTrue(receipt['telegram_url'].startswith('https://t.me/BodySteelClientBot?start=l_'))
        self.assertEqual(self.poll(receipt).json()['data'], {'status': 'pending'})

        self.assertEqual(self.bot_start(receipt), 'login_contact')
        self.assertTrue(self.api.messages[-1][2]['keyboard'][0][0]['request_contact'])
        self.assertEqual(self.share_contact(PHONE), 'login_confirm')
        self.assertIn(PHONE, self.api.messages[-1][1])
        self.assertEqual(self.press(self.confirm_button(0)), 'login_approved')
        self.assertIn('/support', self.api.messages[-1][1], 'a new account mentions moving an old one')

        answer = self.poll(receipt)
        self.assertEqual(answer.status_code, 200)
        data = answer.json()['data']
        user = User.objects.get(phone=PHONE)
        self.assertEqual((data['status'], data['created'], data['phone'], data['email']), ('approved', True, PHONE, ''))
        self.assertEqual(data['token'], user.auth_token.key)
        self.assertEqual((user.first_name, user.email), ('Aziz', None))
        self.assertFalse(user.has_usable_password())
        self.assertIsNotNone(user.phone_verified_at)
        self.assertEqual(CustomerTelegramChat.objects.get(telegram_user_id=TELEGRAM_ID).user, user)
        self.assertEqual(self.poll(receipt).json()['error']['code'], 'login_expired', 'the request is single-use')

    def test_existing_account_is_found_by_phone_and_linked(self):
        user = User.objects.create_user(username='old', email='old@example.test', phone=PHONE, password='x-Old-2026!')
        receipt = self.start(client='app')
        self.bot_start(receipt)
        self.share_contact('998901112233')
        self.press(self.confirm_button(0))
        self.assertIn('приложение', self.api.messages[-1][1])
        self.assertEqual(self.api.messages[-1][2]['inline_keyboard'][0][0]['url'], 'https://bodysteel.uz/app')
        data = self.poll(receipt).json()['data']
        self.assertEqual((data['id'], data['created'], data['email']), (user.pk, False, 'old@example.test'))
        self.assertEqual(User.objects.count(), 1)

    def test_a_linked_chat_confirms_without_sharing_the_contact_again(self):
        user = User.objects.create_user(username='linked', email='l@example.test', phone=PHONE, password='x-Old-2026!')
        CustomerTelegramChat.objects.create(telegram_user_id=TELEGRAM_ID, chat_id=TELEGRAM_ID, user=user, language='ru')
        receipt = self.start()
        self.assertEqual(self.bot_start(receipt), 'login_confirm')
        self.press(self.confirm_button(0))
        self.assertEqual(self.poll(receipt).json()['data']['id'], user.pk)

    def test_declining_in_telegram_cancels_the_sign_in(self):
        receipt = self.start()
        self.bot_start(receipt)
        self.share_contact(PHONE)
        self.assertEqual(self.press(self.confirm_button(1)), 'login_cancelled')
        self.assertEqual(self.poll(receipt).json()['error']['code'], 'login_cancelled')

    def test_someone_elses_contact_is_refused_and_locks_after_three_tries(self):
        receipt = self.start()
        self.bot_start(receipt)
        for attempt in range(3):
            self.share_contact(PHONE, owner=9999)
        request = TelegramLoginRequest.objects.get()
        self.assertEqual(request.state, TelegramLoginRequest.LOCKED)
        self.assertFalse(User.objects.exists())
        self.assertEqual(self.poll(receipt).json()['error']['code'], 'login_expired')

    def test_a_link_opened_by_one_telegram_user_does_not_work_for_another(self):
        receipt = self.start()
        self.bot_start(receipt)
        self.assertEqual(self.bot_start(receipt, sender=3003), 'invalid_link')

    def test_wrong_poll_token_and_expiry(self):
        receipt = self.start()
        self.assertEqual(self.poll(receipt, poll_token='A' * 43).status_code, 404)
        TelegramLoginRequest.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.poll(receipt).json()['error']['code'], 'login_expired')
        self.assertEqual(self.bot_start(receipt), 'invalid_link')

    def test_deleted_account_phone_never_matches(self):
        user = User.objects.create_user(username='gone', email='g@example.test', phone=PHONE, password='x-Old-2026!')
        User.objects.filter(pk=user.pk).update(is_active=False)
        receipt = self.start()
        self.bot_start(receipt)
        self.assertEqual(self.share_contact(PHONE), 'login_unavailable')
        self.assertEqual(self.poll(receipt).json()['error']['code'], 'login_expired')

    # helpers

    def headers(self):
        return {
            'HTTP_X_STOREFRONT_PROXY_TOKEN': TELEGRAM_SETTINGS['BODYSTEEL_STOREFRONT_PROXY_TOKEN'],
            'HTTP_ACCEPT_LANGUAGE': 'ru',
        }

    def start(self, client='web'):
        response = self.client.post('/api/v1/users/telegram/login/start/', {'client': client},
                                    content_type='application/json', **self.headers())
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()['data']

    def poll(self, receipt, poll_token=None):
        return self.client.post('/api/v1/users/telegram/login/poll/', {
            'request_id': receipt['request_id'], 'poll_token': poll_token or receipt['poll_token'],
        }, content_type='application/json', **self.headers())

    def bot_start(self, receipt, sender=TELEGRAM_ID):
        token = parse_qs(urlsplit(receipt['telegram_url']).query)['start'][0]
        return handle_update(self.message(sender, text='/start {}'.format(token)), self.api)

    def share_contact(self, phone, owner=TELEGRAM_ID):
        contact = {'user_id': owner, 'phone_number': phone, 'first_name': 'Aziz'}
        return handle_update(self.message(TELEGRAM_ID, contact=contact), self.api)

    def confirm_button(self, index):
        return self.api.messages[-1][2]['inline_keyboard'][0][index]['callback_data']

    def press(self, data):
        return handle_update({'callback_query': {
            'id': 'cb-1', 'data': data, 'from': {'id': TELEGRAM_ID, 'is_bot': False},
            'message': {'chat': {'id': TELEGRAM_ID, 'type': 'private'}},
        }}, self.api)

    @staticmethod
    def message(sender, text='', contact=None):
        payload = {
            'message_id': 1, 'from': {'id': sender, 'is_bot': False, 'language_code': 'ru'},
            'chat': {'id': sender, 'type': 'private'}, 'text': text,
        }
        if contact:
            payload.pop('text')
            payload['contact'] = contact
        return {'message': payload}
