"""AUTH_TELEGRAM_ONLY closes password registration and reset; sign-in stays for the allowlist."""
import json

from django.test import Client, TestCase, override_settings
from rest_framework.authtoken.models import Token

from users.auth.test_api import API_SETTINGS, PROXY_TOKEN
from users.auth.test_registration import STRONG_PASSWORD
from users.models import User


DEMO = 'demo@bodysteel.test'


@override_settings(**API_SETTINGS, AUTH_TELEGRAM_ONLY=True, AUTH_PASSWORD_SIGNIN_ALLOWLIST=(DEMO,))
class TelegramOnlyTests(TestCase):
    def setUp(self):
        self.demo = User.objects.create_user(username='demo', email=DEMO, phone='+998901230001', password=STRONG_PASSWORD)
        self.shopper = User.objects.create_user(
            username='shopper', email='shopper@example.test', phone='+998901230002', password=STRONG_PASSWORD,
        )

    def post(self, path, body):
        return Client().post(f'/api/v1/users/{path}', data=json.dumps(body), content_type='application/json',
                             headers={'X-Storefront-Proxy-Token': PROXY_TOKEN, 'Accept-Language': 'ru'})

    def test_password_registration_and_reset_are_closed(self):
        for path, body in (
            ('register/', {'email': 'n@example.test', 'phone': '+998901230003', 'username': 'n', 'first_name': 'A',
                           'last_name': 'B', 'password': STRONG_PASSWORD, 'password_confirm': STRONG_PASSWORD}),
            ('phone_verification/', {'email': 'n@example.test', 'phone': '+998901230003'}),
            ('password/forgot/', {'identifier': 'shopper@example.test'}),
        ):
            response = self.post(path, body)
            self.assertEqual(response.status_code, 403, path)
            self.assertEqual(response.json()['error']['code'], 'telegram_login_required', path)
        self.assertEqual(User.objects.count(), 2)

    def test_only_the_allowlisted_demo_account_signs_in_with_a_password(self):
        refused = self.post('signin/', {'identifier': 'shopper@example.test', 'password': STRONG_PASSWORD})
        self.assertEqual(refused.json()['error']['code'], 'telegram_login_required')
        allowed = self.post('signin/', {'identifier': 'DEMO@bodysteel.test', 'password': STRONG_PASSWORD})
        self.assertEqual(allowed.status_code, 200)

    @override_settings(AUTH_TELEGRAM_ONLY=False)
    def test_with_the_switch_off_everyone_signs_in_as_before(self):
        response = self.post('signin/', {'identifier': 'shopper@example.test', 'password': STRONG_PASSWORD})
        self.assertEqual(response.status_code, 200)


@override_settings(**API_SETTINGS)
class PasswordlessDeletionTests(TestCase):
    def test_account_without_password_is_deleted_with_the_typed_confirmation(self):
        user = User(username='tg', phone='+998901230004', email=None)
        user.set_unusable_password()
        user.save()
        token = Token.objects.create(user=user)
        response = self.client.post('/api/v1/users/delete/', {'password': '', 'confirmation': 'DELETE'},
                                    content_type='application/json', HTTP_AUTHORIZATION=f'Token {token.key}')
        self.assertEqual(response.status_code, 204)
        user.refresh_from_db()
        self.assertIsNotNone(user.deleted_at)

    def test_a_wrong_password_still_blocks_deletion(self):
        user = User.objects.create_user(username='pw', email='pw@example.test', phone='+998901230005',
                                        password=STRONG_PASSWORD)
        token = Token.objects.create(user=user)
        response = self.client.post('/api/v1/users/delete/', {'password': 'wrong-password', 'confirmation': 'DELETE'},
                                    content_type='application/json', HTTP_AUTHORIZATION=f'Token {token.key}')
        self.assertEqual(response.status_code, 400)
