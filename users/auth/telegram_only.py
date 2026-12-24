"""The switch that moves shoppers to signing in through Telegram only.

With ``AUTH_TELEGRAM_ONLY`` on, password registration, password reset and the
Telegram-code variants of both answer ``403 telegram_login_required``, and
password sign-in is kept only for ``AUTH_PASSWORD_SIGNIN_ALLOWLIST`` (the store
reviewers' demo account). It stays off until the app version with Telegram
sign-in is in the stores, so older apps keep working meanwhile.
"""
from django.conf import settings

from users.auth.errors import AuthProblem


def telegram_only():
    return bool(getattr(settings, 'AUTH_TELEGRAM_ONLY', False))


def require_password_accounts_open():
    if telegram_only():
        raise _telegram_required()


def require_password_signin_allowed(identifier):
    if not telegram_only():
        return
    allowed = getattr(settings, 'AUTH_PASSWORD_SIGNIN_ALLOWLIST', ())
    if not isinstance(identifier, str) or identifier.strip().lower() not in allowed:
        raise _telegram_required()


def _telegram_required():
    return AuthProblem(403, 'telegram_login_required', 'Sign in through Telegram')
