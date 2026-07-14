"""Proves the two cost/safety invariants: no LLM call ever happens for a
gated plan, and none happens once the daily quota is exhausted."""

import pytest

from accounts.models import PlanTier
from ai import llm

pytestmark = pytest.mark.django_db


@pytest.fixture
def llm_spy(monkeypatch):
    calls: list[str] = []

    def fake_generate(prompt, *, model=None):
        calls.append(prompt)
        return '["msg um", "msg dois", "msg tres"]'

    monkeypatch.setattr(llm, "generate", fake_generate)
    return calls


@pytest.fixture
def scoped_executor(monkeypatch):
    def fake_execute(store_id, sql):
        return (["n"], [[1]])

    monkeypatch.setattr("ai.text2sql.execute_scoped", fake_execute)
    return fake_execute


def test_free_plan_blocked_before_llm(make_tenant, llm_spy):
    _, _, store, client = make_tenant(plan=PlanTier.FREE)
    response = client.post(
        f"/api/stores/{store.pk}/ai/ask/", {"question": "top produtos?"}, format="json"
    )
    assert response.status_code == 403
    assert llm_spy == []  # the provider was never touched


def test_quota_exhaustion_blocks_llm(make_tenant, llm_spy, scoped_executor, monkeypatch, settings):
    settings.AI_DAILY_QUOTA_TEXT_TO_SQL = 2
    monkeypatch.setattr(
        "ai.text2sql.generate_sql", lambda q: "SELECT COUNT(*) AS n FROM analytics_rfm"
    )
    _, _, store, client = make_tenant(plan=PlanTier.PAID)
    url = f"/api/stores/{store.pk}/ai/ask/"

    assert client.post(url, {"question": "q1"}, format="json").status_code == 200
    assert client.post(url, {"question": "q2"}, format="json").status_code == 200
    third = client.post(url, {"question": "q3"}, format="json")
    assert third.status_code == 429
    assert third.data["code"] == "quota_exceeded"


def test_campaign_copy_generates_drafts_within_quota(make_tenant, llm_spy):
    _, _, store, client = make_tenant(plan=PlanTier.PAID)
    response = client.post(
        f"/api/stores/{store.pk}/ai/campaign-copy/",
        {"segment": "at_risk", "offer": "10% off", "tone": "amigável"},
        format="json",
    )
    assert response.status_code == 201
    assert len(response.data["variants"]) == 3
    assert len(llm_spy) == 1


def test_campaign_copy_quota(make_tenant, llm_spy, settings):
    settings.AI_DAILY_QUOTA_COPY = 1
    _, _, store, client = make_tenant(plan=PlanTier.PAID)
    url = f"/api/stores/{store.pk}/ai/campaign-copy/"
    assert client.post(url, {"segment": "loyal"}, format="json").status_code == 201
    assert client.post(url, {"segment": "loyal"}, format="json").status_code == 429
    assert len(llm_spy) == 1  # second request consumed no LLM call


def test_generated_unsafe_sql_rejected_without_execution(
    make_tenant, llm_spy, monkeypatch
):
    monkeypatch.setattr(
        "ai.text2sql.generate_sql", lambda q: "DROP TABLE ingestion_customer"
    )
    executed = []
    monkeypatch.setattr(
        "ai.text2sql.execute_scoped", lambda s, q: executed.append(q) or ([], [])
    )
    _, _, store, client = make_tenant(plan=PlanTier.PAID)
    response = client.post(
        f"/api/stores/{store.pk}/ai/ask/", {"question": "x"}, format="json"
    )
    assert response.status_code == 400
    assert executed == []
