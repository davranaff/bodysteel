"""The customer bot's side of signing in to the site or the app (see ``login.py``)."""
import re
from html import escape

from customer_telegram.configuration import require_configuration
from customer_telegram.keyboards import contact_keyboard, main_menu
from customer_telegram.login import decide_login, login_contact, open_login
from customer_telegram.login_texts import text


START = re.compile(r'^l_[A-Za-z0-9_-]{43}$')
CALLBACK = r'login:(?:ok|no):[0-9a-f]{32}'


def is_login_start(start_parameter):
    return isinstance(start_parameter, str) and start_parameter.startswith('l_')


def handle_login_start(sender_id, chat_id, start_parameter, api):
    if not START.fullmatch(start_parameter):
        _send(api, chat_id, text('ru', 'invalid'))
        return 'invalid_link'
    step = open_login(start_parameter, sender_id, chat_id)
    if step.request is None:
        _send(api, chat_id, text('ru', 'invalid'))
        return 'invalid_link'
    language = step.request.language
    if step.status == 'contact':
        _send(api, chat_id, text(language, 'contact'), contact_keyboard(language))
        return 'login_contact'
    return _ask_confirmation(step.request, api)


def handle_login_contact(chat, contact, api):
    """``None`` when no sign-in waits for a contact (then the contact belongs to a code link)."""
    step = login_contact(chat, contact)
    if step is None:
        return None
    language = step.request.language if step.request else chat.language or 'ru'
    if step.status == 'confirm':
        return _ask_confirmation(step.request, api)
    if step.status == 'mismatch' and step.request.state == step.request.AWAITING_CONTACT:
        _send(api, chat.chat_id, text(language, 'mismatch'), contact_keyboard(language))
        return 'login_mismatch'
    key = 'unavailable' if step.status == 'unavailable' else 'invalid'
    _send(api, chat.chat_id, text(language, key, support=_support()), main_menu(language, chat.chat_id))
    return 'login_' + step.status


def handle_login_callback(chat, data, api):
    _, decision, request_hex = data.split(':')
    step = decide_login(chat, request_hex, decision == 'ok')
    language = step.request.language if step.request else chat.language or 'ru'
    if step.status == 'approved':
        request = step.request
        if request.client == 'app':
            # A universal link: opens the app, which then finishes the sign-in by itself.
            back = {'inline_keyboard': [[{'text': text(language, 'open_app'), 'url': _store('/app')}]]}
            _send(api, chat.chat_id, text(language, 'approved_app'), back)
        else:
            _send(api, chat.chat_id, text(language, 'approved_web'), main_menu(language, chat.chat_id))
        if request.created_account:
            _send(api, chat.chat_id, text(language, 'created', phone=request.user.phone, support=_support()))
        return 'login_approved'
    if step.status == 'cancelled':
        _send(api, chat.chat_id, text(language, 'cancelled'), main_menu(language, chat.chat_id))
        return 'login_cancelled'
    _send(api, chat.chat_id, text(language, 'invalid'), main_menu(language, chat.chat_id))
    return 'invalid_link'


def _ask_confirmation(request, api):
    language = request.language
    user = request.user
    name = ' '.join(part for part in (user.first_name, user.last_name) if part).strip()
    who = '{} ({})'.format(escape(name), escape(user.phone)) if name else escape(user.phone)
    where = text(language, 'where_app' if request.client == 'app' else 'where_web')
    keyboard = {'inline_keyboard': [[
        {'text': text(language, 'yes'), 'callback_data': 'login:ok:{}'.format(request.pk.hex)},
        {'text': text(language, 'no'), 'callback_data': 'login:no:{}'.format(request.pk.hex)},
    ]]}
    _send(api, request.chat.chat_id, text(language, 'confirm', where=where, who=who), keyboard)
    return 'login_confirm'


def _support():
    return _store('/support')


def _store(path):
    return '{}{}'.format(require_configuration().store_origin.rstrip('/'), path)


def _send(api, chat_id, message, reply_markup=None):
    # Sign-in steps stay plain messages (not widget cards): they must show in the
    # notification and work while Telegram refuses widgets.
    return getattr(api, 'send_text', api.send_message)(chat_id, message, reply_markup)
