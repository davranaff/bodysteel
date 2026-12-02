"""Loads the SAVDOQ statistics shown in the admin, through the shared snapshot cache.

Every endpoint answer is kept in `SavdoqReportSnapshot`. A snapshot younger than
`FRESH_FOR` is served without calling SAVDOQ, so the page never polls more than
once per few minutes. When SAVDOQ fails, the last snapshot is served with its
time. A 401 stops all calls until the token changes; a 429 stops them until
Retry-After has passed.
"""
import hashlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from django.utils import timezone

from integration.models import SavdoqReportSnapshot
from integration.reporting.client import (
    ReportingClient,
    ReportingError,
    ReportingRateLimited,
    ReportingUnauthorized,
    configured_token,
)


FRESH_FOR = timedelta(minutes=3)
TOKEN_FRESH_FOR = timedelta(minutes=30)
BLOCK_KEY = '_block'
UNAUTHORIZED_BLOCK = timedelta(hours=24)
# Worst first: the page explains only one problem at a time.
SEVERITY = ('unauthorized', 'forbidden', 'not_configured', 'rate_limited', 'bad_request', 'unavailable')
PATHS = {
    'summary': '/api/v1/reporting/summary',
    'timeline': '/api/v1/reporting/timeline',
    'handoffs': '/api/v1/reporting/handoffs',
    'connections': '/api/v1/reporting/connections',
    'token': '/api/v1/reporting/token',
}
PERIOD_SECTIONS = ('summary', 'timeline', 'handoffs')


@dataclass
class Report:
    sections: dict = field(default_factory=dict)
    fetched_at: datetime | None = None
    stale: bool = False
    problem: str | None = None
    retry_after: int | None = None


def load_report(period, client=None, now=None):
    client = client or ReportingClient()
    now = now or timezone.now()
    keys = _keys(period)
    snapshots = {row.key: row for row in SavdoqReportSnapshot.objects.filter(key__in=[*keys.values(), BLOCK_KEY])}
    report = Report()

    blocked = _active_block(snapshots.get(BLOCK_KEY), now)
    if not client.configured:
        report.problem = 'not_configured'
    elif blocked:
        report.problem = blocked['code']
        report.retry_after = blocked.get('retry_after')
    else:
        due = [name for name, key in keys.items() if _is_due(name, snapshots.get(key), now)]
        errors = _fetch(client, period, due, keys, snapshots, now)
        if errors:
            report.problem = min((error.code for error in errors), key=SEVERITY.index)
            _remember_block(errors, now)
            report.retry_after = next((e.retry_after for e in errors if isinstance(e, ReportingRateLimited)), None)

    used = [snapshots[key] for key in keys.values() if key in snapshots]
    report.sections = {name: snapshots[key].payload for name, key in keys.items() if key in snapshots}
    period_rows = [snapshots[keys[name]] for name in PERIOD_SECTIONS if keys[name] in snapshots]
    report.fetched_at = min((row.fetched_at for row in period_rows or used), default=None)
    report.stale = bool(report.problem and used)
    return report


def _keys(period):
    keys = {name: f'{name}:{period.key}' for name in PERIOD_SECTIONS}
    keys.update(connections='connections', token='token')
    return keys


def _is_due(name, snapshot, now):
    if snapshot is None:
        return True
    return now - snapshot.fetched_at >= (TOKEN_FRESH_FOR if name == 'token' else FRESH_FOR)


def _fetch(client, period, names, keys, snapshots, now):
    if not names:
        return []

    def request(name):
        params = period.params if name in PERIOD_SECTIONS else None
        try:
            return name, client.get(PATHS[name], params), None
        except ReportingError as error:
            return name, None, error

    with ThreadPoolExecutor(max_workers=len(names)) as pool:
        results = list(pool.map(request, names))
    errors = []
    for name, payload, error in results:
        if error is not None:
            errors.append(error)
            continue
        row, _ = SavdoqReportSnapshot.objects.update_or_create(
            key=keys[name], defaults={'payload': payload, 'fetched_at': now},
        )
        snapshots[keys[name]] = row
    return errors


def _remember_block(errors, now):
    unauthorized = any(isinstance(error, ReportingUnauthorized) for error in errors)
    limited = [error.retry_after for error in errors if isinstance(error, ReportingRateLimited)]
    if unauthorized:
        block = {'code': 'unauthorized', 'until': (now + UNAUTHORIZED_BLOCK).isoformat(), 'token': _token_digest()}
    elif limited:
        retry_after = max(limited)
        block = {
            'code': 'rate_limited', 'retry_after': retry_after,
            'until': (now + timedelta(seconds=retry_after)).isoformat(), 'token': _token_digest(),
        }
    else:
        return
    SavdoqReportSnapshot.objects.update_or_create(key=BLOCK_KEY, defaults={'payload': block, 'fetched_at': now})


def _active_block(snapshot, now):
    if snapshot is None:
        return None
    block = snapshot.payload
    if not isinstance(block, dict) or block.get('token') != _token_digest():
        return None  # a new token is a fresh start
    try:
        until = datetime.fromisoformat(block['until'])
    except (KeyError, TypeError, ValueError):
        return None
    if until <= now:
        return None
    if block.get('code') == 'rate_limited':
        block = {**block, 'retry_after': max(1, int((until - now).total_seconds()))}
    return block


def _token_digest():
    # Only a short digest is stored, to notice a replaced token; never the token.
    return hashlib.sha256(configured_token().encode()).hexdigest()[:16]
