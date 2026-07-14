"""Per-store daily quotas for LLM-backed features.

`consume` must be called BEFORE any LLM invocation; it raises QuotaExceeded
without touching the provider when the store is out of budget.
"""

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from accounts.models import Store

from .models import AIUsage

QUOTAS = {
    "text_to_sql": lambda: settings.AI_DAILY_QUOTA_TEXT_TO_SQL,
    "campaign_copy": lambda: settings.AI_DAILY_QUOTA_COPY,
    "explanations": lambda: settings.AI_DAILY_QUOTA_EXPLANATIONS,
}


class QuotaExceeded(Exception):
    def __init__(self, feature: str, limit: int):
        self.feature = feature
        self.limit = limit
        super().__init__(f"Daily quota exceeded for {feature} ({limit}/day)")


def consume(store: Store, feature: str, amount: int = 1) -> None:
    limit = QUOTAS[feature]()
    today = timezone.localdate()
    with transaction.atomic():
        usage, _ = AIUsage.objects.select_for_update().get_or_create(
            store=store, feature=feature, date=today
        )
        if usage.count + amount > limit:
            raise QuotaExceeded(feature, limit)
        usage.count = F("count") + amount
        usage.save(update_fields=["count"])


def remaining(store: Store, feature: str) -> int:
    limit = QUOTAS[feature]()
    today = timezone.localdate()
    used = (
        AIUsage.objects.filter(store=store, feature=feature, date=today)
        .values_list("count", flat=True)
        .first()
        or 0
    )
    return max(limit - used, 0)
