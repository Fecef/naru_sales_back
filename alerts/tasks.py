import logging

from celery import shared_task

from accounts.models import Store

logger = logging.getLogger(__name__)


@shared_task
def evaluate_alerts_all_stores() -> None:
    from .engine import evaluate_alerts

    for store in Store.objects.select_related("organization").iterator():
        try:
            evaluate_alerts(store)
        except Exception:
            logger.exception("Alert evaluation failed for store %s", store.pk)
