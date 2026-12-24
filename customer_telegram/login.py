"""Sign-in through the customer bot, without a password.

1. The site or the app starts a request and gets a ``t.me`` link plus a secret poll token.
2. In the bot the shopper shares their contact once (Telegram vouches for the phone);
   the account with that phone is used, or a new one is made on it.
3. The bot asks to confirm; on «Войти» the request is approved.
4. The client polls; the first poll after approval consumes the request and gets the token.
"""
import base64
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework.authtoken.models import Token

from customer_telegram.configuration import require_configuration
from customer_telegram.links import bind_chat_to_user, get_or_create_chat
from customer_telegram.login_models import TelegramLoginRequest as Login
from customer_telegram.security import build_deep_link, link_digest, new_start_parameter
from store.utils.format_phone import format_phone_number
from users.auth.audit import record
from users.auth.errors import AuthProblem
from users.auth.presenter import user_payload
from users.auth.rate_limits import (
    CUSTOMER_TELEGRAM_LINK, TELEGRAM_LOGIN_IP, TELEGRAM_LOGIN_POLL, consume,
)
from users.models import User
from users.utils.random_username import random_username


CLIENTS = ('web', 'app')
NAME_LIMIT = 150


@dataclass(frozen=True)
class LoginReceipt:
    request_id: str
    poll_token: str
    telegram_url: str
    expires_in: int


@dataclass(frozen=True)
class BotStep:
    status: str
    request: Login | None = None


def start_login(remote_address, language, client):
    configuration = require_configuration()
    now = timezone.now()
    consume(TELEGRAM_LOGIN_IP, remote_address, now)
    start = new_start_parameter('login')
    poll = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip('=')
    request = Login.objects.create(
        start_digest=link_digest(start), poll_digest=_poll_digest(poll), language=language,
        client=client if client in CLIENTS else 'web',
        contact_attempts_remaining=configuration.contact_max_attempts,
        expires_at=now + timedelta(seconds=configuration.link_ttl_seconds),
    )
    return LoginReceipt(str(request.pk), poll, build_deep_link(start), configuration.link_ttl_seconds)


def poll_login(request_id, poll_token):
    now = timezone.now()
    consume(TELEGRAM_LOGIN_POLL, str(request_id), now)
    with transaction.atomic():
        request = Login.objects.select_for_update(of=('self',)).select_related('user').filter(
            pk=request_id,
        ).first()
        if request is None or not hmac.compare_digest(request.poll_digest, _poll_digest(poll_token)):
            raise AuthProblem(404, 'login_not_found', 'Sign-in request not found')
        if request.state in Login.OPEN_STATES:
            if request.expires_at > now:
                return {'status': 'pending'}
            _set_state(request, Login.EXPIRED)
        if request.state == Login.CANCELLED:
            raise AuthProblem(410, 'login_cancelled', 'Sign-in was declined in Telegram')
        if request.state != Login.APPROVED or not _active(request.user):
            raise AuthProblem(410, 'login_expired', 'Sign-in request expired')
        token, _ = Token.objects.get_or_create(user=request.user)
        request.state, request.consumed_at = Login.CONSUMED, now
        request.save(update_fields=('state', 'consumed_at', 'updated_at'))
        record('signin', 'success', user_id=request.user_id, channel='telegram')
        return {
            'status': 'approved', 'created': request.created_account,
            'user': user_payload(request.user, token),
        }


def open_login(start_parameter, telegram_user_id, chat_id):
    """``/start l_…`` in the bot: bind the request to this chat and say what comes next."""
    now = timezone.now()
    try:
        consume(CUSTOMER_TELEGRAM_LINK, start_parameter, now)
    except AuthProblem:
        return BotStep('invalid')
    chat = get_or_create_chat(telegram_user_id, chat_id)
    if chat is None:
        return BotStep('invalid')
    with transaction.atomic():
        request = Login.objects.select_for_update(of=('self',)).filter(
            start_digest=link_digest(start_parameter),
        ).first()
        if not _open(request, now) or request.chat_id not in (None, chat.pk):
            return BotStep('invalid')
        user = chat.user if _active(chat.user) else None
        request.chat, request.user = chat, user
        request.state = Login.AWAITING_CONFIRM if user else Login.AWAITING_CONTACT
        request.save(update_fields=('chat', 'user', 'state', 'updated_at'))
        return BotStep('confirm' if user else 'contact', request)


def login_contact(chat, contact):
    """A shared contact while a sign-in waits for one; ``None`` when no sign-in waits."""
    now = timezone.now()
    pending = Login.objects.filter(
        chat=chat, state=Login.AWAITING_CONTACT, expires_at__gt=now,
    ).order_by('-created_at').first()
    if pending is None:
        return None
    phone = _contact_phone(chat, contact)
    with transaction.atomic():
        request = Login.objects.select_for_update(of=('self',)).get(pk=pending.pk)
        if not _open(request, now) or request.state != Login.AWAITING_CONTACT:
            return BotStep('invalid')
        if phone is None:
            request.contact_attempts_remaining = max(0, request.contact_attempts_remaining - 1)
            if request.contact_attempts_remaining == 0:
                request.state = Login.LOCKED
            request.save(update_fields=('contact_attempts_remaining', 'state', 'updated_at'))
            return BotStep('mismatch', request)
        user = User.objects.select_for_update().filter(phone=phone).first()
        if user is not None and not _active(user):
            _set_state(request, Login.LOCKED)
            return BotStep('unavailable', request)
        created = user is None
        if created:
            user = _create_user(phone, contact, now)
        elif user.phone_verified_at is None:
            user.phone_verified_at = now
            user.save(update_fields=['phone_verified_at'])
        bind_chat_to_user(chat, user, now)
        request.user, request.created_account, request.state = user, created, Login.AWAITING_CONFIRM
        request.save(update_fields=('user', 'created_account', 'state', 'updated_at'))
        return BotStep('confirm', request)


def decide_login(chat, request_hex, approve):
    """The «Войти» / «Это не я» buttons under the confirmation message."""
    now = timezone.now()
    try:
        request_id = uuid.UUID(hex=request_hex)
    except ValueError:
        return BotStep('invalid')
    with transaction.atomic():
        request = Login.objects.select_for_update(of=('self',)).select_related('user').filter(
            pk=request_id, chat=chat,
        ).first()
        if not _open(request, now) or request.state != Login.AWAITING_CONFIRM:
            return BotStep('invalid')
        if not approve:
            _set_state(request, Login.CANCELLED)
            return BotStep('cancelled', request)
        if not _active(request.user) or chat.user_id != request.user_id:
            _set_state(request, Login.LOCKED)
            return BotStep('invalid', request)
        request.state, request.approved_at = Login.APPROVED, now
        request.save(update_fields=('state', 'approved_at', 'updated_at'))
        return BotStep('approved', request)


def _create_user(phone, contact, now):
    user = User(
        username=random_username(), phone=phone, email=None, phone_verified_at=now,
        first_name=_name(contact.get('first_name')), last_name=_name(contact.get('last_name')),
    )
    user.set_unusable_password()
    user.save()
    record('signup', 'success', user_id=user.pk, channel='telegram')
    return user


def _contact_phone(chat, contact):
    if not isinstance(contact, dict) or contact.get('user_id') != chat.telegram_user_id:
        return None
    raw = contact.get('phone_number')
    if not isinstance(raw, str):
        return None
    phone = format_phone_number(raw)
    return phone if len(phone) == 13 and phone.startswith('+998') and phone[1:].isdigit() else None


def _open(request, now):
    if request is None or request.state not in Login.OPEN_STATES:
        return False
    if request.expires_at <= now:
        _set_state(request, Login.EXPIRED)
        return False
    return True


def _set_state(request, state):
    request.state = state
    request.save(update_fields=('state', 'updated_at'))


def _active(user):
    return bool(user and user.is_active and user.deleted_at is None)


def _name(value):
    return value.strip()[:NAME_LIMIT] if isinstance(value, str) else ''


def _poll_digest(poll_token):
    # Domain-separated from start links, which use the same HMAC key.
    return link_digest('poll:{}'.format(poll_token))
