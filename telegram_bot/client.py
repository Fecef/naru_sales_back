"""Thin Telegram Bot API client.

Only the handful of methods we need; no bot framework. Every call is a
no-op returning None when TELEGRAM_BOT_TOKEN is unset, so the app is
inert in environments without a configured bot.
"""

import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

API_BASE = "https://api.telegram.org"
TIMEOUT_SECONDS = 15


def _call(method: str, payload: dict) -> dict | None:
    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        return None
    try:
        response = requests.post(
            f"{API_BASE}/bot{token}/{method}", json=payload, timeout=TIMEOUT_SECONDS
        )
        data = response.json()
    except requests.RequestException:
        logger.exception("Telegram API call failed: %s", method)
        return None
    if not data.get("ok"):
        logger.error("Telegram API error on %s: %s", method, data.get("description"))
        return None
    return data.get("result")


def send_message(chat_id: int, text: str, reply_markup: dict | None = None) -> dict | None:
    payload: dict = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    return _call("sendMessage", payload)


def send_chat_action(chat_id: int, action: str = "typing") -> dict | None:
    return _call("sendChatAction", {"chat_id": chat_id, "action": action})


def answer_callback_query(callback_query_id: str, text: str = "") -> dict | None:
    return _call("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": text})


def set_webhook(url: str, secret: str) -> dict | None:
    return _call(
        "setWebhook",
        {"url": url, "secret_token": secret, "allowed_updates": ["message", "callback_query"]},
    )


def delete_webhook() -> dict | None:
    return _call("deleteWebhook", {})
