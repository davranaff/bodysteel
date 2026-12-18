import uuid

from django.conf import settings
from django.db import models


class TelegramLoginRequest(models.Model):
    """One sign-in on the site or in the app, confirmed in the customer bot.

    The client holds the request id and a secret poll token; the bot holds a
    secret start parameter. Only HMAC digests of both secrets are stored. The
    request is single-use: the first poll after approval consumes it and
    receives the session token.
    """

    AWAITING_START = 'awaiting_start'
    AWAITING_CONTACT = 'awaiting_contact'
    AWAITING_CONFIRM = 'awaiting_confirm'
    APPROVED = 'approved'
    CONSUMED = 'consumed'
    CANCELLED = 'cancelled'
    EXPIRED = 'expired'
    LOCKED = 'locked'
    STATE_CHOICES = (
        (AWAITING_START, 'Ожидает запуска бота'),
        (AWAITING_CONTACT, 'Ожидает отправки контакта'),
        (AWAITING_CONFIRM, 'Ожидает подтверждения'),
        (APPROVED, 'Подтверждён'),
        (CONSUMED, 'Использован'),
        (CANCELLED, 'Отклонён'),
        (EXPIRED, 'Истёк'),
        (LOCKED, 'Заблокирован'),
    )
    OPEN_STATES = (AWAITING_START, AWAITING_CONTACT, AWAITING_CONFIRM)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    start_digest = models.CharField(max_length=64, unique=True, editable=False, verbose_name='Хеш ссылки')
    poll_digest = models.CharField(max_length=64, editable=False, verbose_name='Хеш ключа ожидания')
    language = models.CharField(max_length=2, verbose_name='Язык')
    client = models.CharField(max_length=16, default='web', verbose_name='Откуда вход')
    state = models.CharField(max_length=20, choices=STATE_CHOICES, default=AWAITING_START, verbose_name='Состояние')
    chat = models.ForeignKey(
        'customer_telegram.CustomerTelegramChat', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='login_requests', verbose_name='Telegram-клиент',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE,
        related_name='telegram_login_requests', verbose_name='Пользователь',
    )
    created_account = models.BooleanField(default=False, verbose_name='Создан новый аккаунт')
    contact_attempts_remaining = models.PositiveSmallIntegerField(default=3, verbose_name='Осталось попыток')
    expires_at = models.DateTimeField(db_index=True, verbose_name='Действует до')
    approved_at = models.DateTimeField(null=True, blank=True, verbose_name='Подтверждён')
    consumed_at = models.DateTimeField(null=True, blank=True, verbose_name='Использован')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Создан')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Обновлён')

    class Meta:
        verbose_name = 'Вход через Telegram'
        verbose_name_plural = 'Входы через Telegram'
        constraints = [
            models.CheckConstraint(
                condition=models.Q(state__in=('approved', 'consumed'), user__isnull=False)
                | ~models.Q(state__in=('approved', 'consumed')),
                name='customer_tg_login_approved_has_user',
            ),
        ]

    def __str__(self):
        return 'Вход через Telegram {}'.format(self.pk)
