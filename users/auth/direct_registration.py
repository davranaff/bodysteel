"""Registration without a one-time code, for the time OTP delivery is not available.

With ``AUTH_REGISTRATION_OTP`` off, ``POST /api/v1/users/register/`` creates the account in one step
from the same fields as the two-step flow plus the password. The phone stays unconfirmed
(``phone_verified_at`` is empty) until the shopper confirms it later. The same per-phone, per-email
and per-IP limits, duplicate checks and password validators apply. With the switch on (the default)
the route answers 403 ``registration_otp_required`` and the code flow is the only way in.
"""
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.authtoken.models import Token

from users.auth.audit import record
from users.auth.errors import AuthProblem
from users.auth.presenter import user_payload
from users.auth.registration import RegistrationService


def registration_otp_required():
    return bool(getattr(settings, 'AUTH_REGISTRATION_OTP', True))


class DirectRegistrationService:
    def __init__(self, clock=timezone.now):
        self.clock = clock

    def register(self, values, remote_address):
        if registration_otp_required():
            raise AuthProblem(403, 'registration_otp_required', 'Registration needs a verification code')
        now = self.clock()
        email, phone, username = values['email'].lower(), values['phone'], values['username']
        RegistrationService._consume_start_limits(email, phone, remote_address, now)
        RegistrationService._reject_existing_account(email, phone, username)
        candidate = _Applicant(email, phone, username, values['first_name'], values['last_name'])
        try:
            with transaction.atomic():
                user = RegistrationService._create_user(candidate, values['password'], None)
                token, _ = Token.objects.get_or_create(user=user)
        except IntegrityError:
            raise AuthProblem(409, 'account_exists', 'Account already exists') from None
        record('registration_complete', 'success', user_id=user.pk, channel='direct')
        return user_payload(user, token)


class _Applicant:
    """The fields ``RegistrationService._create_user`` reads from a challenge."""

    def __init__(self, email, phone, username, first_name, last_name):
        self.email = email
        self.phone = phone
        self.username = username
        self.first_name = first_name
        self.last_name = last_name
