import logging

from celery import shared_task

from . import handlers

logger = logging.getLogger(__name__)


@shared_task
def handle_update(update: dict) -> None:
    try:
        handlers.handle(update)
    except Exception:
        # Never retry into Telegram: a crash here must not re-run LLM calls
        # or double-send messages. Log and drop.
        logger.exception("Failed to handle Telegram update %s", update.get("update_id"))
