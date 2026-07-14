import hashlib
import hmac
import json
import logging
import urllib.request

from celery import shared_task
from django.utils import timezone

from accounts.features import Feature, store_has_feature
from accounts.models import Store

logger = logging.getLogger(__name__)


@shared_task
def evaluate_triggers_all_stores() -> None:
    from .engine import evaluate_triggers

    for store in Store.objects.select_related("organization").iterator():
        if not store_has_feature(store, Feature.ACTIVATION):
            continue
        try:
            created = evaluate_triggers(store)
            if created:
                deliver_pending_events.delay(store.pk)
        except Exception:
            logger.exception("Trigger evaluation failed for store %s", store.pk)


def sign_payload(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def post_webhook(url: str, body: bytes, signature: str) -> None:
    """Isolated transport so tests can monkeypatch it."""
    request = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-Naru-Signature": f"sha256={signature}",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=10):
        pass


@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def deliver_pending_events(self, store_id: int) -> None:
    from .models import ActionEvent, Webhook

    webhook = Webhook.objects.filter(store_id=store_id, active=True).first()
    if webhook is None:
        return
    pending = ActionEvent.objects.filter(
        store_id=store_id, delivered_at__isnull=True
    ).select_related("customer", "product")[:200]
    if not pending:
        return
    body = json.dumps(
        {
            "store_id": store_id,
            "events": [
                {
                    "id": event.pk,
                    "trigger": event.trigger,
                    "customer_id": event.customer_id,
                    "customer_name": event.customer.name,
                    "sku": event.product.sku if event.product else None,
                    "payload": event.payload,
                    "created_at": event.created_at.isoformat(),
                }
                for event in pending
            ],
        }
    ).encode()
    signature = sign_payload(webhook.secret, body)
    try:
        post_webhook(webhook.url, body, signature)
    except Exception as exc:
        raise self.retry(exc=exc)
    ActionEvent.objects.filter(pk__in=[e.pk for e in pending]).update(
        delivered_at=timezone.now()
    )
