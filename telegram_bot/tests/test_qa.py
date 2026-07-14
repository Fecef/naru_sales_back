"""Bot Q&A invariants: the chat boundary enforces the same plan-gate and
quota guarantees as the API — a gated or exhausted store never reaches
the LLM provider."""

import pytest
from django.utils import timezone

from accounts.models import PlanTier
from ai import llm
from ai.models import AIUsage
from telegram_bot import handlers
from telegram_bot.formatting import format_result
from telegram_bot.models import TelegramLink

from .conftest import message_update

pytestmark = pytest.mark.django_db

CHAT_ID = 777


@pytest.fixture
def llm_spy(monkeypatch):
    calls = []

    def fake_generate(prompt, *, model=None):
        calls.append(prompt)
        return "SELECT COUNT(*) AS n FROM analytics_rfm"

    monkeypatch.setattr(llm, "generate", fake_generate)
    return calls


@pytest.fixture
def scoped_executor(monkeypatch):
    monkeypatch.setattr("ai.text2sql.execute_scoped", lambda store_id, sql: (["n"], [[7]]))


def linked(make_tenant, plan):
    user, _, store, _ = make_tenant(plan=plan)
    TelegramLink.objects.create(user=user, chat_id=CHAT_ID, active_store=store)
    return store


def test_free_plan_blocked_without_llm_call(make_tenant, outbox, llm_spy):
    linked(make_tenant, PlanTier.FREE)
    handlers.handle(message_update(CHAT_ID, "quanto vendi?"))
    assert outbox["messages"][0]["text"] == handlers.MSG_UPGRADE
    assert llm_spy == []


def test_quota_exhausted_without_llm_call(make_tenant, outbox, llm_spy, settings):
    settings.AI_DAILY_QUOTA_TEXT_TO_SQL = 5
    store = linked(make_tenant, PlanTier.PAID)
    AIUsage.objects.create(store=store, feature="text_to_sql", date=timezone.localdate(), count=5)

    handlers.handle(message_update(CHAT_ID, "quanto vendi?"))

    assert outbox["messages"][0]["text"] == handlers.MSG_QUOTA
    assert llm_spy == []


def test_paid_plan_question_answered_with_typing_action(
    make_tenant, outbox, llm_spy, scoped_executor
):
    linked(make_tenant, PlanTier.PAID)
    handlers.handle(message_update(CHAT_ID, "quantos clientes tenho?"))
    assert outbox["actions"] == [(CHAT_ID, "typing")]
    assert outbox["messages"][0]["text"] == "n: <b>7</b>"
    assert len(llm_spy) == 1


def test_unsafe_sql_gets_safe_reply(make_tenant, outbox, monkeypatch, scoped_executor):
    monkeypatch.setattr(llm, "generate", lambda p, *, model=None: "DROP TABLE ingestion_customer")
    linked(make_tenant, PlanTier.PAID)

    handlers.handle(message_update(CHAT_ID, "apague tudo"))

    text = outbox["messages"][0]["text"]
    assert text == handlers.MSG_QUERY_FAILED
    assert "DROP" not in text  # no SQL or internals leaked


def test_format_scalar():
    assert format_result({"columns": ["total"], "rows": [[1234]]}) == "total: <b>1234</b>"


def test_format_empty():
    assert "Não encontrei" in format_result({"columns": ["a"], "rows": []})


def test_format_table():
    out = format_result(
        {"columns": ["sku", "revenue"], "rows": [["A-1", 10.5], ["B-2", 3.0]]}
    )
    assert out.startswith("<pre>")
    assert "A-1" in out and "10.50" in out
    assert "Mostrando" not in out


def test_format_table_truncates_with_note():
    rows = [[f"SKU-{i}", i] for i in range(40)]
    out = format_result({"columns": ["sku", "units"], "rows": rows})
    assert "SKU-14" in out and "SKU-15" not in out
    assert "Mostrando 15 de 40 linhas" in out
    assert len(out) <= 4096


def test_format_escapes_html():
    out = format_result({"columns": ["name"], "rows": [["<script>x</script>"]]})
    assert "<script>" not in out
