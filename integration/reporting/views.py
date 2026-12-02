"""Admin page «AI-ассистент»: SAVDOQ statistics for the store team."""
from django.core.exceptions import PermissionDenied
from django.template.response import TemplateResponse
from django.utils import timezone

from integration.reporting import presentation
from integration.reporting.periods import PRESETS, period_for
from integration.reporting.service import load_report


PERMISSION = 'integration.view_savdoqreportsnapshot'
PROBLEMS = {
    'not_configured': (
        'SAVDOQ не подключён',
        'Владелец workspace создаёт токен в консоли SAVDOQ: «Каналы → API статистики» → «Создать токен». '
        'Токен вида svq_rpt_… записывают на сервере в SAVDOQ_STATS_TOKEN и перезапускают бэкенд.',
    ),
    'unauthorized': (
        'Переподключите SAVDOQ',
        'Токен статистики не принят: он неверный, отозван или истёк. Создайте новый в консоли SAVDOQ '
        '(«Каналы → API статистики») и замените SAVDOQ_STATS_TOKEN на сервере. До замены запросы не отправляются.',
    ),
    'forbidden': (
        'Аналитика недоступна',
        'SAVDOQ ответил, что для этого workspace аналитика не включена. Уточните тариф у SAVDOQ.',
    ),
    'rate_limited': (
        'SAVDOQ просит подождать',
        'Слишком много запросов к статистике. Показаны последние сохранённые данные.',
    ),
    'bad_request': (
        'SAVDOQ не принял период',
        'Выберите другой период. Если ошибка повторяется, сообщите разработчикам.',
    ),
    'unavailable': (
        'SAVDOQ временно недоступен',
        'Показаны последние сохранённые данные. Страница сама запросит свежие при следующем открытии.',
    ),
}


def savdoq_stats(request, admin_site):
    if not (request.user.is_superuser or request.user.has_perm(PERMISSION)):
        raise PermissionDenied
    period = period_for(request.GET.get('days'))
    report = load_report(period)
    sections = report.sections
    has_data = any(name in sections for name in ('summary', 'timeline', 'handoffs'))
    title, detail = PROBLEMS.get(report.problem, (None, None))
    context = {
        **admin_site.each_context(request),
        'title': 'AI-ассистент',
        'subtitle': 'Статистика SAVDOQ',
        'period': period,
        'presets': [{'days': days, 'active': days == period.days} for days in PRESETS],
        'has_data': has_data,
        'problem': report.problem and {
            'code': report.problem, 'title': title, 'detail': detail, 'retry_after': report.retry_after,
        },
        'stale': report.stale,
        'fetched_at': timezone.localtime(report.fetched_at).strftime('%d.%m.%Y %H:%M') if report.fetched_at else '',
        'funnel': presentation.funnel(sections.get('summary')),
        'usage': presentation.usage(sections.get('summary')),
        'usage_missing': presentation.usage_missing(sections.get('summary')),
        'timeline': presentation.timeline(sections.get('timeline')),
        'handoffs': presentation.handoffs(sections.get('handoffs')),
        'connections': presentation.connections(sections.get('connections')),
        'token_notice': presentation.token_notice(sections.get('token')),
    }
    return TemplateResponse(request, 'admin/savdoq_stats.html', context)
