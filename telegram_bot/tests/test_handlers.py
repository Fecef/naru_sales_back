import datetime as dt

import pytest
from django.utils import timezone

from accounts.models import Store
from telegram_bot import handlers
from telegram_bot.models import TelegramLink, TelegramLinkCode

from .conftest import callback_update, message_update

pytestmark = pytest.mark.django_db

CHAT_ID = 555


def test_start_with_code_links_chat(make_tenant, outbox):
    user, _, store, _ = make_tenant()
    code = TelegramLinkCode.issue_for(user)

    handlers.handle(message_update(CHAT_ID, f"/start {code.code}"))

    link = TelegramLink.active_for_chat(CHAT_ID)
    assert link is not None
    assert link.user == user
    assert link.active_store == store
    assert link.telegram_username == "merchant"
    assert store.name in outbox["messages"][0]["text"]


def test_bare_code_from_unlinked_chat_links(make_tenant, outbox):
    user, _, _, _ = make_tenant()
    code = TelegramLinkCode.issue_for(user)

    handlers.handle(message_update(CHAT_ID, code.code))

    assert TelegramLink.active_for_chat(CHAT_ID) is not None


def test_expired_code_gets_invalid_reply(make_tenant, outbox):
    user, _, _, _ = make_tenant()
    code = TelegramLinkCode.issue_for(user)
    code.expires_at = timezone.now() - dt.timedelta(seconds=1)
    code.save(update_fields=["expires_at"])

    handlers.handle(message_update(CHAT_ID, f"/start {code.code}"))

    assert TelegramLink.active_for_chat(CHAT_ID) is None
    assert outbox["messages"][0]["text"] == handlers.MSG_INVALID_CODE


def test_unlinked_chat_gets_instructions_and_no_data(make_tenant, outbox):
    make_tenant()
    handlers.handle(message_update(CHAT_ID, "quanto vendi essa semana?"))
    assert outbox["messages"][0]["text"] == handlers.MSG_LINK_INSTRUCTIONS
    assert outbox["actions"] == []  # question pipeline never started


def test_relink_after_revoke_reactivates(make_tenant, outbox):
    user, _, store, _ = make_tenant()
    TelegramLink.objects.create(
        user=user, chat_id=CHAT_ID, active_store=store, revoked_at=timezone.now()
    )
    code = TelegramLinkCode.issue_for(user)

    handlers.handle(message_update(CHAT_ID, code.code))

    assert TelegramLink.active_for_chat(CHAT_ID) is not None


def test_store_command_lists_accessible_stores(make_tenant, outbox):
    user, org, store, _ = make_tenant()
    second = Store.objects.create(organization=org, name="Second store")
    TelegramLink.objects.create(user=user, chat_id=CHAT_ID, active_store=store)

    handlers.handle(message_update(CHAT_ID, "/store"))

    keyboard = outbox["messages"][0]["reply_markup"]["inline_keyboard"]
    labels = [row[0]["text"] for row in keyboard]
    assert labels == [store.name, second.name]


def test_store_switch_via_callback(make_tenant, outbox):
    user, org, store, _ = make_tenant()
    second = Store.objects.create(organization=org, name="Second store")
    link = TelegramLink.objects.create(user=user, chat_id=CHAT_ID, active_store=store)

    handlers.handle(callback_update(CHAT_ID, f"store:{second.pk}"))

    link.refresh_from_db()
    assert link.active_store == second


def test_inaccessible_store_switch_refused(make_tenant, outbox):
    user, _, store, _ = make_tenant()
    _, _, other_store, _ = make_tenant(email="other@example.com")
    link = TelegramLink.objects.create(user=user, chat_id=CHAT_ID, active_store=store)

    handlers.handle(callback_update(CHAT_ID, f"store:{other_store.pk}"))

    link.refresh_from_db()
    assert link.active_store == store
    assert handlers.MSG_STORE_DENIED in outbox["callbacks"]


def test_lost_membership_falls_back_before_answering(make_tenant, outbox, monkeypatch):
    """Active store re-validated per message: a store moved out of reach is
    replaced by an accessible one, never queried."""
    user, org, store, _ = make_tenant(plan="paid")
    second = Store.objects.create(organization=org, name="Second store")
    link = TelegramLink.objects.create(user=user, chat_id=CHAT_ID, active_store=second)
    asked = []
    monkeypatch.setattr(
        "ai.text2sql.ask", lambda s, q: asked.append(s) or {"columns": ["n"], "rows": [[1]]}
    )
    second.delete()  # membership to the active store disappears

    handlers.handle(message_update(CHAT_ID, "quantos clientes tenho?"))

    link.refresh_from_db()
    assert link.active_store == store
    assert asked == [store]
