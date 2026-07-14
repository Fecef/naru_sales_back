"""Identity binding between Telegram chats and merchant accounts.

A chat is never trusted on its own: the merchant proves ownership by
generating a short-lived single-use code in the dashboard and sending it
to the bot. Revocation is soft (`revoked_at`) so links stay auditable.
"""

import datetime as dt
import secrets

from django.conf import settings
from django.db import models
from django.utils import timezone

from accounts.models import Store, User


class TelegramLinkCode(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="telegram_link_codes")
    code = models.CharField(max_length=16, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)

    @classmethod
    def issue_for(cls, user: User) -> "TelegramLinkCode":
        return cls.objects.create(
            user=user,
            code=secrets.token_hex(4).upper(),
            expires_at=timezone.now()
            + dt.timedelta(minutes=settings.TELEGRAM_LINK_CODE_TTL_MINUTES),
        )

    @classmethod
    def redeem(cls, code: str) -> "TelegramLinkCode | None":
        """Atomically consumes a valid code; returns None if unknown, expired,
        or already used."""
        now = timezone.now()
        updated = cls.objects.filter(
            code=code.strip().upper(), used_at__isnull=True, expires_at__gt=now
        ).update(used_at=now)
        if not updated:
            return None
        return cls.objects.get(code=code.strip().upper())

    def __str__(self):
        return f"code for {self.user.email} (expires {self.expires_at:%H:%M})"


class TelegramLink(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="telegram_links")
    chat_id = models.BigIntegerField(unique=True)
    telegram_username = models.CharField(max_length=64, blank=True)
    active_store = models.ForeignKey(
        Store, on_delete=models.SET_NULL, null=True, related_name="telegram_links"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    @classmethod
    def active_for_chat(cls, chat_id: int) -> "TelegramLink | None":
        return (
            cls.objects.filter(chat_id=chat_id, revoked_at__isnull=True)
            .select_related("user", "active_store__organization")
            .first()
        )

    def revoke(self) -> None:
        if self.revoked_at is None:
            self.revoked_at = timezone.now()
            self.save(update_fields=["revoked_at"])

    def __str__(self):
        state = "revoked" if self.revoked_at else "active"
        return f"chat {self.chat_id} -> {self.user.email} ({state})"
