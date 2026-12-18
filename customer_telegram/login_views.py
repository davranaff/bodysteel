"""Storefront boundary for signing in through Telegram (called by the Next.js adapter only)."""
from rest_framework import serializers

from customer_telegram.api_views import TelegramStorefrontView
from customer_telegram.login import CLIENTS, poll_login, start_login
from users.auth.client_ip import client_ip
from users.auth.responses import success_response
from users.auth.serializers import StrictSerializer


class LoginStartSerializer(StrictSerializer):
    client = serializers.ChoiceField(choices=CLIENTS)


class LoginPollSerializer(StrictSerializer):
    request_id = serializers.UUIDField()
    poll_token = serializers.RegexField(r'^[A-Za-z0-9_-]{43}$', trim_whitespace=False)


class TelegramLoginStartView(TelegramStorefrontView):
    def post(self, request):
        def operation(language):
            values = self.validated(LoginStartSerializer, request.data)
            receipt = start_login(client_ip(request), language, values['client'])
            return success_response({
                'request_id': receipt.request_id,
                'poll_token': receipt.poll_token,
                'telegram_url': receipt.telegram_url,
                'expires_in': receipt.expires_in,
            }, 201, language)

        return self.execute(request, operation)


class TelegramLoginPollView(TelegramStorefrontView):
    def post(self, request):
        def operation(language):
            values = self.validated(LoginPollSerializer, request.data)
            result = poll_login(values['request_id'], values['poll_token'])
            if result['status'] != 'approved':
                return success_response({'status': result['status']}, 200, language)
            # Flat like every other sign-in answer, so the adapter can start the session the same way.
            return success_response(
                {**result['user'], 'status': 'approved', 'created': result['created']}, 200, language,
            )

        return self.execute(request, operation)
