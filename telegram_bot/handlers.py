"""Update routing: linking, store switching, and data Q&A.

Security posture mirrors the API layer and is re-checked on EVERY message:
membership via the same query shape as accounts.scoping, plan gating via
accounts.features before any LLM call, and quotas inside text2sql.ask.
A revoked link or lost membership takes effect on the next message.
"""

import logging
import re
from html import escape

from accounts.features import Feature, store_has_feature
from accounts.models import Store, User
from ai import text2sql
from ai.llm import LLMNotConfigured
from ai.quota import QuotaExceeded

from . import client
from .formatting import format_result
from .models import TelegramLink, TelegramLinkCode

logger = logging.getLogger(__name__)

CODE_RE = re.compile(r"^[0-9A-Fa-f]{8}$")

MSG_LINK_INSTRUCTIONS = (
    "Este chat ainda não está vinculado a uma conta Naru.\n"
    "Gere um código em <b>Configurações → Telegram</b> no painel e envie aqui "
    "(ou use /start CODIGO)."
)
MSG_INVALID_CODE = "Código inválido ou expirado. Gere um novo código no painel e tente de novo."
MSG_NO_STORE = "Sua conta não tem acesso a nenhuma loja. Verifique no painel."
MSG_UPGRADE = (
    "As perguntas por IA estão disponíveis nos planos pagos. "
    "Faça upgrade no painel para usar o assistente."
)
MSG_QUOTA = "A cota diária de perguntas por IA da loja acabou. Ela renova amanhã."
MSG_LLM_DOWN = "O assistente está temporariamente indisponível. Tente mais tarde."
MSG_QUERY_FAILED = (
    "Não consegui responder essa pergunta. Tente reformular — por exemplo, "
    "\"quanto vendi na última semana?\" ou \"quais os 10 produtos mais vendidos?\"."
)
MSG_HELP = (
    "Envie uma pergunta sobre seus dados, por exemplo:\n"
    "• quanto vendi na última semana?\n"
    "• quais clientes estão em risco de churn?\n\n"
    "Comandos:\n"
    "/store — trocar a loja ativa\n"
    "/help — esta ajuda"
)
MSG_STORE_DENIED = "Você não tem acesso a essa loja."


def accessible_stores(user: User):
    """Same membership rule as accounts.scoping.StoreScopedMixin."""
    return Store.objects.filter(organization__memberships__user=user).select_related(
        "organization"
    )


def _resolve_store(link: TelegramLink) -> Store | None:
    """Active store re-validated against current memberships; falls back to
    the first accessible store (and persists it) if the active one was lost."""
    stores = accessible_stores(link.user)
    if link.active_store_id and stores.filter(pk=link.active_store_id).exists():
        return link.active_store
    fallback = stores.order_by("pk").first()
    if fallback is not None and link.active_store_id != fallback.pk:
        link.active_store = fallback
        link.save(update_fields=["active_store"])
    return fallback


def _handle_link(chat: dict, code_text: str) -> None:
    chat_id = chat["id"]
    code = TelegramLinkCode.redeem(code_text)
    if code is None:
        client.send_message(chat_id, MSG_INVALID_CODE)
        return
    store = accessible_stores(code.user).order_by("pk").first()
    if store is None:
        client.send_message(chat_id, MSG_NO_STORE)
        return
    TelegramLink.objects.update_or_create(
        chat_id=chat_id,
        defaults={
            "user": code.user,
            "telegram_username": chat.get("username", "") or "",
            "active_store": store,
            "revoked_at": None,
        },
    )
    client.send_message(
        chat_id,
        f"Conta vinculada! Loja ativa: <b>{escape(store.name)}</b>.\n" + MSG_HELP,
    )


def _handle_store_command(link: TelegramLink) -> None:
    stores = list(accessible_stores(link.user).order_by("pk"))
    if not stores:
        client.send_message(link.chat_id, MSG_NO_STORE)
        return
    keyboard = {
        "inline_keyboard": [
            [{"text": store.name, "callback_data": f"store:{store.pk}"}] for store in stores
        ]
    }
    client.send_message(link.chat_id, "Escolha a loja ativa:", reply_markup=keyboard)


def _handle_question(link: TelegramLink, question: str) -> None:
    store = _resolve_store(link)
    if store is None:
        client.send_message(link.chat_id, MSG_NO_STORE)
        return
    # Plan gate BEFORE any LLM work; quota is consumed inside ask(), also
    # before the LLM call, so gated/exhausted paths never reach the provider.
    if not store_has_feature(store, Feature.TEXT_TO_SQL):
        client.send_message(link.chat_id, MSG_UPGRADE)
        return
    client.send_chat_action(link.chat_id, "typing")
    try:
        result = text2sql.ask(store, question)
    except QuotaExceeded:
        client.send_message(link.chat_id, MSG_QUOTA)
        return
    except LLMNotConfigured:
        client.send_message(link.chat_id, MSG_LLM_DOWN)
        return
    except text2sql.TextToSQLError:
        client.send_message(link.chat_id, MSG_QUERY_FAILED)
        return
    except Exception:
        logger.exception("Telegram question failed for store %s", store.pk)
        client.send_message(link.chat_id, MSG_QUERY_FAILED)
        return
    client.send_message(link.chat_id, format_result(result))


def _handle_callback(callback: dict) -> None:
    chat_id = (callback.get("message") or {}).get("chat", {}).get("id")
    data = callback.get("data", "") or ""
    if chat_id is None or not data.startswith("store:"):
        return
    link = TelegramLink.active_for_chat(chat_id)
    if link is None:
        client.answer_callback_query(callback["id"], MSG_LINK_INSTRUCTIONS[:180])
        return
    try:
        store_id = int(data.split(":", 1)[1])
    except ValueError:
        return
    store = accessible_stores(link.user).filter(pk=store_id).first()
    if store is None:
        client.answer_callback_query(callback["id"], MSG_STORE_DENIED)
        return
    link.active_store = store
    link.save(update_fields=["active_store"])
    client.answer_callback_query(callback["id"], "Loja alterada.")
    client.send_message(chat_id, f"Loja ativa: <b>{escape(store.name)}</b>")


def handle(update: dict) -> None:
    """Entry point for one Telegram update (called from the Celery task)."""
    if "callback_query" in update:
        _handle_callback(update["callback_query"])
        return
    message = update.get("message") or {}
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    if chat_id is None:
        return
    text = (message.get("text") or "").strip()
    if not text:
        return

    link = TelegramLink.active_for_chat(chat_id)

    if text.startswith("/start"):
        arg = text[len("/start") :].strip()
        if arg and CODE_RE.match(arg):
            _handle_link(chat, arg)
        else:
            client.send_message(chat_id, MSG_HELP if link else MSG_LINK_INSTRUCTIONS)
        return

    if link is None:
        if CODE_RE.match(text):
            _handle_link(chat, text)
        else:
            client.send_message(chat_id, MSG_LINK_INSTRUCTIONS)
        return

    if text.startswith("/help"):
        client.send_message(chat_id, MSG_HELP)
        return
    if text.startswith("/store"):
        _handle_store_command(link)
        return
    _handle_question(link, text)
