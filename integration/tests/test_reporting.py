from datetime import datetime, timedelta, timezone as dt_timezone
from unittest import mock

import httpx
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from integration.models import SavdoqReportSnapshot
from integration.reporting.client import (
    ReportingClient,
    ReportingNotConfigured,
    ReportingRateLimited,
    ReportingUnauthorized,
    ReportingUnavailable,
)
from integration.reporting.periods import period_for
from integration.reporting.service import load_report


TOKEN = 'svq_rpt_' + 'a' * 40
SUMMARY = {
    'conversations': 1234, 'recommendationsShown': 900, 'recommendationsClicked': 90,
    'cartAdded': 30, 'checkoutStarted': 12, 'humanHandoffs': 4, 'ordersAttributed': 7,
    'attributedRevenueAmount': 2450000, 'attributedCurrency': 'UZS',
    'recommendationCtr': 0.1, 'addToCartRate': 0.333, 'checkoutRate': 0.4,
    'usage': {'responses': 1500, 'failures': 15, 'latency': {'p50UpperBoundMs': 2400, 'p95UpperBoundMs': 6100},
              'toolCalls': 400, 'toolSuccesses': 396, 'totalTokens': 5_000_000, 'estimatedCostMicrousd': 12_340_000},
}
ANSWERS = {
    '/api/v1/reporting/summary': SUMMARY,
    '/api/v1/reporting/timeline': {'items': [
        {'date': '2026-11-30', 'conversationsStarted': 10, 'cartAdded': 2},
        {'date': '2026-12-01', 'conversationsStarted': 0, 'cartAdded': 0},
        {'date': '2026-12-02', 'conversationsStarted': 5, 'cartAdded': 1},
    ]},
    '/api/v1/reporting/handoffs': {'cases': {'total': 4, 'open': 1, 'assigned': 1, 'resolved': 2}, 'channels': [
        {'channel': 'telegram', 'replies': 6, 'pending': 1, 'delivered': 5, 'failed': 0, 'deliveryRate': 0.83},
    ]},
    '/api/v1/reporting/connections': {'items': [{
        'connectionId': 'c1', 'provider': 'bodysteel', 'baseUrl': 'https://api.bodysteel.uz', 'enabled': True,
        'lifecycleStatus': 'ready', 'products': {'ru': 310, 'uz': 305, 'total': 312},
        'latestSync': {'status': 'succeeded', 'finishedAt': '2026-12-02T10:00:00Z'},
    }]},
    '/api/v1/reporting/token': {'tokenId': 't1', 'name': 'Наш дашборд', 'expiresAt': None},
}


def transport(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


class FakeClient:
    configured = True

    def __init__(self, error=None):
        self.calls = []
        self.error = error

    def get(self, path, params=None):
        self.calls.append(path)
        if self.error:
            raise self.error
        return ANSWERS[path]


class ClientTests(SimpleTestCase):
    def test_sends_the_bearer_token_and_period(self):
        seen = {}

        def handler(request):
            seen.update(auth=request.headers['Authorization'], url=str(request.url))
            return httpx.Response(200, json=SUMMARY)

        client = ReportingClient(TOKEN, 'https://rag.example.test', transport(handler))
        self.assertEqual(client.get('/api/v1/reporting/summary', {'from': 'a', 'to': 'b'}), SUMMARY)
        self.assertEqual(seen['auth'], f'Bearer {TOKEN}')
        self.assertEqual(seen['url'], 'https://rag.example.test/api/v1/reporting/summary?from=a&to=b')

    def test_503_is_retried_twice_with_a_pause(self):
        calls, pauses = [], []
        client = ReportingClient(TOKEN, 'https://rag.example.test',
                                 transport(lambda r: calls.append(r) or httpx.Response(503)), sleep=pauses.append)
        with self.assertRaises(ReportingUnavailable):
            client.get('/api/v1/reporting/summary')
        self.assertEqual(len(calls), 3)
        self.assertEqual(len(pauses), 2)

    def test_401_is_never_retried(self):
        calls = []
        client = ReportingClient(TOKEN, 'https://rag.example.test',
                                 transport(lambda r: calls.append(r) or httpx.Response(401)), sleep=lambda s: None)
        with self.assertRaises(ReportingUnauthorized):
            client.get('/api/v1/reporting/summary')
        self.assertEqual(len(calls), 1)

    def test_429_reports_retry_after(self):
        client = ReportingClient(TOKEN, 'https://rag.example.test',
                                 transport(lambda r: httpx.Response(429, headers={'Retry-After': '17'})))
        with self.assertRaises(ReportingRateLimited) as raised:
            client.get('/api/v1/reporting/summary')
        self.assertEqual(raised.exception.retry_after, 17)

    @override_settings(SAVDOQ_STATS_TOKEN='not-a-stats-token')
    def test_other_tokens_count_as_not_configured(self):
        with self.assertRaises(ReportingNotConfigured):
            ReportingClient(client=transport(lambda r: httpx.Response(200, json={}))).get('/x')

    def test_periods_are_whole_utc_days(self):
        period = period_for('7', now=datetime(2026, 12, 2, 21, 30, tzinfo=dt_timezone.utc))
        self.assertEqual(period.params, {'from': '2026-11-26T00:00:00Z', 'to': '2026-12-03T00:00:00Z'})
        self.assertEqual(period_for('5').days, 30)


@override_settings(SAVDOQ_STATS_TOKEN=TOKEN)
class ServiceTests(TestCase):
    def setUp(self):
        self.period = period_for(30)

    def test_fresh_snapshots_are_served_without_calling_savdoq(self):
        first = FakeClient()
        load_report(self.period, first)
        self.assertEqual(len(first.calls), 5)
        second = FakeClient()
        report = load_report(self.period, second)
        self.assertEqual(second.calls, [])
        self.assertEqual(report.sections['summary']['conversations'], 1234)
        self.assertIsNone(report.problem)

    def test_outage_shows_the_last_saved_data(self):
        load_report(self.period, FakeClient())
        SavdoqReportSnapshot.objects.update(fetched_at=timezone.now() - timedelta(minutes=10))
        report = load_report(self.period, FakeClient(ReportingUnavailable()))
        self.assertEqual(report.problem, 'unavailable')
        self.assertTrue(report.stale)
        self.assertEqual(report.sections['summary']['conversations'], 1234)

    def test_401_stops_requests_until_the_token_changes(self):
        report = load_report(self.period, FakeClient(ReportingUnauthorized()))
        self.assertEqual(report.problem, 'unauthorized')
        blocked = FakeClient()
        self.assertEqual(load_report(self.period, blocked).problem, 'unauthorized')
        self.assertEqual(blocked.calls, [])
        with override_settings(SAVDOQ_STATS_TOKEN='svq_rpt_' + 'b' * 40):
            renewed = FakeClient()
            self.assertIsNone(load_report(self.period, renewed).problem)
            self.assertEqual(len(renewed.calls), 5)

    def test_429_waits_for_retry_after(self):
        load_report(self.period, FakeClient(ReportingRateLimited(30)))
        waiting = FakeClient()
        report = load_report(self.period, waiting)
        self.assertEqual((report.problem, waiting.calls), ('rate_limited', []))
        self.assertLessEqual(report.retry_after, 30)
        later = timezone.now() + timedelta(seconds=31)
        resumed = FakeClient()
        self.assertIsNone(load_report(self.period, resumed, now=later).problem)
        self.assertEqual(len(resumed.calls), 5)


@override_settings(SAVDOQ_STATS_TOKEN=TOKEN)
class AdminPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_superuser(username='owner', email='o@example.test', phone='+998900000091', password='x-Strong-2026')
        cls.manager = users.create_user(username='manager', email='m@example.test', phone='+998900000092', password='x-Strong-2026', is_staff=True)

    def page(self, user, client=None):
        self.client.force_login(user)
        with mock.patch('integration.reporting.service.ReportingClient', return_value=client or FakeClient()):
            return self.client.get(reverse('admin:savdoq-stats'), {'days': 7})

    def test_owner_sees_the_statistics(self):
        response = self.page(self.owner)
        self.assertEqual(response.status_code, 200)
        for text in ('Как ассистент продаёт', '1 234', '2 450 000 сум', 'CTR 10,0%', '2,4 с', '$12,34', 'Telegram', 'Работает', '312'):
            self.assertContains(response, text)
        self.assertNotContains(response, TOKEN)

    def test_missing_usage_is_explained_not_shown_as_zeros(self):
        answers = {**ANSWERS, '/api/v1/reporting/summary': {**SUMMARY, 'usage': {'responses': 0}}}
        with mock.patch.dict(ANSWERS, answers):
            response = self.page(self.owner)
        self.assertContains(response, 'SAVDOQ пока не передаёт эти данные')
        self.assertNotContains(response, 'Ответов ассистента')

    def test_staff_needs_the_view_permission(self):
        self.assertEqual(self.page(self.manager).status_code, 403)
        self.manager.user_permissions.add(Permission.objects.get(codename='view_savdoqreportsnapshot'))
        self.assertEqual(self.page(self.manager).status_code, 200)

    def test_unauthorized_token_asks_to_reconnect(self):
        response = self.page(self.owner, FakeClient(ReportingUnauthorized()))
        self.assertContains(response, 'Переподключите SAVDOQ')

    @override_settings(SAVDOQ_STATS_TOKEN='')
    def test_missing_token_explains_the_setup(self):
        response = self.page(self.owner, mock.Mock(configured=False))
        self.assertContains(response, 'SAVDOQ не подключён')
        self.assertContains(response, 'SAVDOQ_STATS_TOKEN')
