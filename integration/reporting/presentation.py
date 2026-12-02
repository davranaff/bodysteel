"""Turns SAVDOQ statistics JSON into what the admin template shows. Missing fields read as zero."""
from datetime import datetime, timedelta

from django.utils import timezone


CURRENCY_LABELS = {'UZS': 'сум', 'USD': '$'}
CHANNEL_LABELS = {'widget': 'Виджет на сайте', 'telegram': 'Telegram'}
LIFECYCLE = {
    'ready': ('Работает', 'success'),
    'syncing': ('Синхронизируется', 'info'),
    'sync_queued': ('В очереди на синхронизацию', 'info'),
    'attention_required': ('Требует внимания', 'warning'),
    'verification_required': ('Нужна проверка подключения', 'warning'),
    'disabled': ('Отключено', 'muted'),
}
SYNC_STATUS = {'succeeded': 'успешно', 'success': 'успешно', 'failed': 'с ошибкой', 'running': 'идёт', 'queued': 'в очереди'}
TOKEN_WARNING = timedelta(days=14)


def funnel(summary):
    s = summary or {}
    revenue = _int(s.get('attributedRevenueAmount'))
    currency = CURRENCY_LABELS.get(str(s.get('attributedCurrency') or '').upper(), s.get('attributedCurrency') or '')
    return [
        _card('Диалоги', s.get('conversations'), 'начатых разговоров с ассистентом'),
        _card('Показано товаров', s.get('recommendationsShown'), 'рекомендаций в ответах'),
        _card('Клики по товарам', s.get('recommendationsClicked'), f"CTR {_percent(s.get('recommendationCtr'))}"),
        _card('Добавили в корзину', s.get('cartAdded'), f"{_percent(s.get('addToCartRate'))} — конверсия в корзину"),
        _card('Начали оформление', s.get('checkoutStarted'), f"{_percent(s.get('checkoutRate'))} — конверсия в заказ"),
        _card('Заказы с ассистентом', s.get('ordersAttributed'), f'{number(revenue)} {currency}'.strip(), accent=True),
        _card('Передано оператору', s.get('humanHandoffs'), 'диалогов, где нужен человек'),
    ]


def usage(summary):
    u = (summary or {}).get('usage') or {}
    latency = u.get('latency') or {}
    responses = _int(u.get('responses'))
    failures = _int(u.get('failures'))
    tool_calls = _int(u.get('toolCalls'))
    cost = _int(u.get('estimatedCostMicrousd')) / 1_000_000
    return [
        {'label': 'Ответов ассистента', 'value': number(responses), 'hint': f'{number(u.get("rounds"))} раундов'},
        {
            'label': 'Ошибки', 'value': number(failures),
            'hint': f'{_share(failures, responses + failures)} запросов', 'tone': 'danger' if failures else '',
        },
        {
            'label': 'Время ответа', 'value': _seconds(latency.get('p50UpperBoundMs')),
            'hint': f"медиана, 95% — до {_seconds(latency.get('p95UpperBoundMs'))}",
        },
        {
            'label': 'Вызовы инструментов', 'value': number(tool_calls),
            'hint': f"{_share(_int(u.get('toolSuccesses')), tool_calls)} успешно",
        },
        {
            'label': 'Токены модели', 'value': number(u.get('totalTokens')),
            'hint': f"вход {number(u.get('inputTokens'))} · выход {number(u.get('outputTokens'))}",
        },
        {'label': 'Оценка расходов', 'value': '$' + f'{cost:,.2f}'.replace(',', ' ').replace('.', ','), 'hint': 'по данным SAVDOQ'},
    ]


def usage_missing(summary):
    """SAVDOQ may count conversations before it reports model usage; zeros there would mislead."""
    s = summary or {}
    return _int(s.get('conversations')) > 0 and not _int((s.get('usage') or {}).get('responses'))


def timeline(payload):
    items = [item for item in (payload or {}).get('items') or [] if isinstance(item, dict)]
    peak = max((_int(item.get('conversationsStarted')) for item in items), default=0)
    days = []
    for item in items:
        conversations = _int(item.get('conversationsStarted'))
        carts = _int(item.get('cartAdded'))
        days.append({
            'date': _day(item.get('date')),
            'conversations': conversations,
            'carts': carts,
            'height': round(conversations * 100 / peak) if peak else 0,
            # Share of that day's bar: carts come from those conversations.
            'cart_share': round(min(carts, conversations) * 100 / conversations) if conversations else 0,
        })
    total = sum(day['conversations'] for day in days)
    labels = [days[0]['date'], days[len(days) // 2]['date'], days[-1]['date']] if len(days) > 2 else [d['date'] for d in days]
    return {'days': days, 'peak': peak, 'total': total, 'labels': labels, 'empty': total == 0}


def handoffs(payload):
    p = payload or {}
    cases = p.get('cases') or {}
    channels = []
    for channel in p.get('channels') or []:
        if not isinstance(channel, dict):
            continue
        channels.append({
            'name': CHANNEL_LABELS.get(channel.get('channel'), channel.get('channel') or '—'),
            'replies': number(channel.get('replies')),
            'delivered': number(channel.get('delivered')),
            'pending': _int(channel.get('pending')),
            'failed': _int(channel.get('failed')),
            'rate': _percent(channel.get('deliveryRate')),
            'p50': _seconds(channel.get('p50DeliveryMs')),
            'p95': _seconds(channel.get('p95DeliveryMs')),
            'oldest_pending': moment(channel.get('oldestPendingAt')),
        })
    return {
        'cases': [
            {'label': 'Всего обращений', 'value': number(cases.get('total'))},
            {'label': 'Ждут оператора', 'value': number(cases.get('open')), 'tone': 'warning' if _int(cases.get('open')) else ''},
            {'label': 'Взяты в работу', 'value': number(cases.get('assigned'))},
            {'label': 'Решены', 'value': number(cases.get('resolved'))},
        ],
        'channels': channels,
    }


def connections(payload):
    rows = []
    for item in (payload or {}).get('items') or []:
        if not isinstance(item, dict):
            continue
        status, tone = LIFECYCLE.get(item.get('lifecycleStatus'), (item.get('lifecycleStatus') or '—', 'muted'))
        products = item.get('products') or {}
        sync = item.get('latestSync') or {}
        rows.append({
            'provider': item.get('provider') or 'Магазин',
            'url': item.get('baseUrl') or '',
            'status': status if item.get('enabled', True) else 'Отключено',
            'tone': tone if item.get('enabled', True) else 'muted',
            'products_total': number(products.get('total')),
            'products_ru': number(products.get('ru')),
            'products_uz': number(products.get('uz')),
            'sync_status': SYNC_STATUS.get(sync.get('status'), sync.get('status') or ''),
            'sync_failed': sync.get('status') == 'failed',
            'sync_at': moment(sync.get('finishedAt')),
        })
    return rows


def token_notice(payload, now=None):
    expires_at = _parse((payload or {}).get('expiresAt'))
    if expires_at is None:
        return None
    left = expires_at - (now or timezone.now())
    if left > TOKEN_WARNING:
        return None
    return {'expires': moment(expires_at.isoformat()), 'days': max(0, left.days)}


def number(value):
    return f'{_int(value):,}'.replace(',', ' ')


def moment(value):
    parsed = _parse(value)
    return timezone.localtime(parsed).strftime('%d.%m.%Y %H:%M') if parsed else ''


def _card(label, value, hint, accent=False):
    return {'label': label, 'value': number(value), 'hint': hint, 'accent': accent}


def _int(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _percent(value):
    try:
        share = float(value or 0)
    except (TypeError, ValueError):
        share = 0.0
    return f'{share * 100:.1f}%'.replace('.', ',')


def _share(part, whole):
    return _percent(part / whole) if whole else '0,0%'


def _seconds(milliseconds):
    value = _int(milliseconds)
    if not value:
        return '—'
    return f'{value / 1000:.1f} с'.replace('.', ',') if value >= 1000 else f'{value} мс'


def _day(value):
    try:
        return datetime.strptime(str(value), '%Y-%m-%d').strftime('%d.%m')
    except ValueError:
        return str(value or '')


def _parse(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None
