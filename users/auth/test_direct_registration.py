"""One-step registration while OTP delivery is switched off."""
import json

from django.test import Client, TestCase, override_settings
from rest_framework.authtoken.models import Token

from users.auth.test_api import API_SETTINGS, PROXY_TOKEN
from users.auth.test_registration import STRONG_PASSWORD
from users.models import User

URL = '/api/v1/users/register/'


def payload(**changes):
    return {
        'email': 'Direct@Example.test',
        'phone': '+998901234571',
        'username': 'direct',
        'first_name': 'Aziz',
        'last_name': 'Karimov',
        'password': STRONG_PASSWORD,
        'password_confirm': STRONG_PASSWORD,
        **changes,
    }


@override_settings(**API_SETTINGS, AUTH_REGISTRATION_OTP=False)
class DirectRegistrationTests(TestCase):
    def post(self, body, **headers):
        return Client().post(URL, data=json.dumps(body), content_type='application/json', headers={
            'X-Storefront-Proxy-Token': PROXY_TOKEN, 'Accept-Language': 'ru', **headers,
        })

    def test_creates_the_account_and_signs_in_without_a_code(self):
        response = self.post(payload())
        self.assertEqual(response.status_code, 201)
        data = response.json()['data']
        user = User.objects.get(phone='+998901234571')
        self.assertEqual((user.email, user.username, user.first_name), ('direct@example.test', 'direct', 'Aziz'))
        self.assertIsNone(user.phone_verified_at, 'the phone is not confirmed by this flow')
        self.assertTrue(user.check_password(STRONG_PASSWORD))
        self.assertEqual(data['token'], Token.objects.get(user=user).key)

    def test_existing_phone_email_or_username_is_refused(self):
        self.assertEqual(self.post(payload()).status_code, 201)
        for changes in ({'email': 'other@example.test', 'username': 'other'},
                        {'phone': '+998901234572', 'username': 'other'},
                        {'phone': '+998901234573', 'email': 'third@example.test'}):
            response = self.post(payload(**changes))
            self.assertEqual(response.status_code, 409, changes)
            self.assertEqual(response.json()['error']['code'], 'account_exists')
        self.assertEqual(User.objects.count(), 1)

    def test_invalid_input_is_refused(self):
        for body in (payload(password_confirm='Different-pass-2026!'), payload(username='  '),
                     payload(phone='901234571'), {**payload(), 'is_staff': True}):
            self.assertEqual(self.post(body).status_code, 400)
        weak = self.post(payload(password='12345678', password_confirm='12345678'))
        self.assertEqual(weak.json()['error']['code'], 'invalid_password')
        self.assertFalse(User.objects.exists())

    def test_per_phone_limit_applies(self):
        statuses = [self.post(payload(email=f'u{i}@example.test', username=f'u{i}')).status_code
                    for i in range(4)]
        self.assertEqual(statuses[0], 201)
        self.assertEqual(statuses[-1], 429)

    def test_proxy_token_is_required(self):
        response = Client().post(URL, data=json.dumps(payload()), content_type='application/json',
                                 headers={'Accept-Language': 'ru'})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(User.objects.exists())


@override_settings(**API_SETTINGS)
class DirectRegistrationOffTests(TestCase):
    def test_code_flow_stays_the_only_way_by_default(self):
        response = Client().post(URL, data=json.dumps(payload()), content_type='application/json', headers={
            'X-Storefront-Proxy-Token': PROXY_TOKEN, 'Accept-Language': 'ru',
        })
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()['error']['code'], 'registration_otp_required')
        self.assertFalse(User.objects.exists())
