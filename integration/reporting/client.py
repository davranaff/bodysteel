"""HTTP client for the read-only SAVDOQ statistics API (svq_rpt_ tokens)."""
import json
import re
import time
from urllib.parse import urlparse

import httpx
from django.conf import settings


TOKEN = re.compile(r'^svq_rpt_[A-Za-z0-9._~-]{8,4096}$')
RETRY_AFTER_SECONDS = re.compile(r'^\d{1,6}$')
MAXIMUM_RESPONSE_BYTES = 2 * 1024 * 1024
# 503 is a temporary failure: two more tries, with a short pause before each.
UNAVAILABLE_RETRY_PAUSES = (0.6, 1.2)
DEFAULT_RETRY_AFTER = 60


class ReportingError(Exception):
    """A SAVDOQ statistics request failed; `code` says how the page explains it."""

    code = 'unavailable'

    def __init__(self, detail=''):
        super().__init__(detail or self.code)


class ReportingNotConfigured(ReportingError):
    code = 'not_configured'


class ReportingUnauthorized(ReportingError):
    """401: missing, wrong, revoked or expired token. Never retried."""

    code = 'unauthorized'


class ReportingForbidden(ReportingError):
    code = 'forbidden'


class ReportingBadRequest(ReportingError):
    code = 'bad_request'


class ReportingRateLimited(ReportingError):
    code = 'rate_limited'

    def __init__(self, retry_after):
        super().__init__(f'retry after {retry_after}s')
        self.retry_after = retry_after


class ReportingUnavailable(ReportingError):
    code = 'unavailable'


def configured_token():
    token = getattr(settings, 'SAVDOQ_STATS_TOKEN', '') or ''
    return token if TOKEN.fullmatch(token) else ''


def configured_origin():
    value = getattr(settings, 'SAVDOQ_STATS_ORIGIN', '') or ''
    parsed = urlparse(value)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.path not in ('', '/') or parsed.query:
        return ''
    return f'https://{parsed.netloc}'


class ReportingClient:
    def __init__(self, token=None, origin=None, client=None, sleep=time.sleep):
        self._token = configured_token() if token is None else token
        self._origin = configured_origin() if origin is None else origin
        self._sleep = sleep
        self._client = client or httpx.Client(
            follow_redirects=False,
            timeout=httpx.Timeout(6.0, connect=3.0),
            trust_env=False,
        )

    @property
    def configured(self):
        return bool(self._token and self._origin)

    def get(self, path, params=None):
        if not self.configured:
            raise ReportingNotConfigured()
        for pause in (*UNAVAILABLE_RETRY_PAUSES, None):
            try:
                return self._get_once(path, params)
            except ReportingUnavailable:
                if pause is None:
                    raise
                self._sleep(pause)
        raise ReportingUnavailable()

    def _get_once(self, path, params):
        try:
            with self._client.stream(
                'GET',
                f'{self._origin}{path}',
                params=params,
                headers={'Authorization': f'Bearer {self._token}', 'Accept': 'application/json'},
            ) as response:
                status = response.status_code
                retry_after = response.headers.get('Retry-After')
                body = _read_bounded(response)
        except httpx.HTTPError:
            raise ReportingUnavailable('transport failed') from None
        if status == 200:
            return _parse_object(body)
        if status == 401:
            raise ReportingUnauthorized()
        if status == 403:
            raise ReportingForbidden()
        if status == 400:
            raise ReportingBadRequest(_problem_detail(body))
        if status == 429:
            raise ReportingRateLimited(_retry_after(retry_after))
        if status == 503:
            raise ReportingUnavailable('status 503')
        # Any other answer is not something a retry would fix.
        raise _FinalUnavailable(f'status {status}')


class _FinalUnavailable(ReportingError):
    code = 'unavailable'


def _read_bounded(response):
    chunks = []
    size = 0
    for chunk in response.iter_bytes():
        size += len(chunk)
        if size > MAXIMUM_RESPONSE_BYTES:
            raise _FinalUnavailable('response too large')
        chunks.append(chunk)
    return b''.join(chunks)


def _parse_object(body):
    try:
        value = json.loads(body)
    except ValueError:
        raise _FinalUnavailable('invalid JSON') from None
    if not isinstance(value, dict):
        raise _FinalUnavailable('unexpected JSON')
    return value


def _problem_detail(body):
    try:
        value = json.loads(body)
    except ValueError:
        return ''
    detail = value.get('detail') if isinstance(value, dict) else ''
    return detail[:200] if isinstance(detail, str) else ''


def _retry_after(value):
    if isinstance(value, str) and RETRY_AFTER_SECONDS.fullmatch(value.strip()):
        return max(1, int(value.strip()))
    return DEFAULT_RETRY_AFTER
