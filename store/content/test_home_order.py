"""Home shelves follow the last product update; a product view is not an update."""
from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone

from integration.models import IntegrationWebhookEvent
from integration.tests.fixtures import WEBHOOK_SETTINGS
from store.models import Product


def make_product(slug, age_days, **fields):
    product = Product.objects.create(
        name_ru=slug, name_uz=slug, slug=slug, price=100000, quantity=3, **fields,
    )
    # auto_now would stamp "now"; update() sets the time the test needs.
    Product.objects.filter(pk=product.pk).update(updated_at=timezone.now() - timedelta(days=age_days))
    return product


class HomeOrderTests(TestCase):
    def home(self):
        return self.client.get('/api/v1/store/home/').json()['data']

    def test_new_arrivals_and_sale_follow_the_last_update(self):
        old = make_product('old-edit', 9, discounted_price=90000)
        fresh = make_product('fresh-edit', 1, discounted_price=90000)
        middle = make_product('middle-edit', 5)
        home = self.home()
        self.assertEqual([item['id'] for item in home['latest_products']], [fresh.pk, middle.pk, old.pk])
        self.assertEqual([item['id'] for item in home['sale_products']], [fresh.pk, old.pk])

    def test_in_stock_products_stay_ahead_of_sold_out_ones(self):
        sold_out = make_product('sold-out', 0)
        Product.objects.filter(pk=sold_out.pk).update(quantity=0)
        available = make_product('available', 7)
        self.assertEqual([item['id'] for item in self.home()['latest_products']], [available.pk, sold_out.pk])

    @override_settings(**WEBHOOK_SETTINGS)
    def test_viewing_a_product_counts_the_view_without_touching_the_update_time(self):
        viewed = make_product('viewed', 9)
        other = make_product('other', 1)
        before = Product.objects.get(pk=viewed.pk).updated_at
        events = IntegrationWebhookEvent.objects.count()

        response = self.client.get(f'/api/v1/store/products/{viewed.slug}/')

        self.assertEqual(response.status_code, 200)
        viewed.refresh_from_db()
        self.assertEqual(viewed.view_count, 1)
        self.assertEqual(viewed.updated_at, before)
        self.assertEqual(IntegrationWebhookEvent.objects.count(), events)
        self.assertEqual([item['id'] for item in self.home()['latest_products']], [other.pk, viewed.pk])
