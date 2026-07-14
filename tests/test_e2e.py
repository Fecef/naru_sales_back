"""End-to-end journeys through the real API surface (task 8.3).

Celery runs eagerly in tests, so upload -> mapping -> pipeline -> insights all
execute inline through the exact production code path. Only the two external
boundaries are faked: the LLM provider and the read-only Postgres executor.
"""

import io

import pytest

from accounts.models import PlanTier
from ai import llm

pytestmark = pytest.mark.django_db

# Two repeat buyers (Ana 3x, Bruno 2x) and one one-off (Carla) across
# Jan-Mar 2026, in a Nuvemshop-style export.
FIXTURE_CSV = """\
Número do pedido,Data do pedido,Nome do comprador,CPF/CNPJ,E-mail,Telefone,SKU,Nome do produto,Quantidade,Valor total
1001,05/01/2026 10:00,Ana Souza,529.982.247-25,ana@example.com,(11) 98888-7777,CAFE-500,Cafe Torrado 500g,2,"R$ 79,80"
1002,10/01/2026 09:00,Bruno Lima,111.444.777-35,bruno@example.com,(21) 96666-5555,CAFE-500,Cafe Torrado 500g,1,"R$ 39,90"
1003,04/02/2026 11:00,Ana Souza,529.982.247-25,ana@example.com,(11) 98888-7777,CAFE-500,Cafe Torrado 500g,1,"R$ 39,90"
1004,20/02/2026 15:00,Carla Dias,,carla@example.com,,FILTRO-01,Filtro de Papel,1,"R$ 10,00"
1005,06/03/2026 10:00,Ana Souza,529.982.247-25,ana@example.com,(11) 98888-7777,CAFE-500,Cafe Torrado 500g,1,"R$ 39,90"
1006,09/03/2026 09:00,Bruno Lima,111.444.777-35,bruno@example.com,(21) 96666-5555,FILTRO-01,Filtro de Papel,2,"R$ 20,00"
"""


@pytest.fixture
def media_tmp(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    return tmp_path


def run_upload_flow(client, store):
    """Upload the fixture, confirm the proposed mapping, return final status."""
    file = io.BytesIO(FIXTURE_CSV.encode("utf-8"))
    file.name = "pedidos.csv"
    response = client.post(
        f"/api/stores/{store.pk}/uploads/", {"file": file}, format="multipart"
    )
    assert response.status_code == 202
    upload_id = response.data["job_id"]

    detail = client.get(f"/api/stores/{store.pk}/uploads/{upload_id}/")
    assert detail.data["status"] == "needs_mapping"
    mapping = {
        field: info["column"] for field, info in detail.data["proposed_mapping"].items()
    }
    response = client.put(
        f"/api/stores/{store.pk}/uploads/{upload_id}/mapping/",
        {"mapping": mapping},
        format="json",
    )
    assert response.status_code == 200
    return client.get(f"/api/stores/{store.pk}/uploads/{upload_id}/").data


def test_free_tier_journey_upload_to_insights(make_tenant, media_tmp):
    _, _, store, client = make_tenant(plan=PlanTier.FREE)

    detail = run_upload_flow(client, store)
    assert detail["status"] == "completed"
    assert detail["row_count"] == 6

    kpis = client.get(f"/api/stores/{store.pk}/insights/kpis/")
    assert kpis.status_code == 200
    assert kpis.data["status"] == "ok"
    assert kpis.data["customers"] == 3
    assert kpis.data["repeat_customers"] == 2
    assert kpis.data["repurchase_rate"] == pytest.approx(0.6667)

    rfm = client.get(f"/api/stores/{store.pk}/insights/rfm/")
    assert rfm.status_code == 200
    assert sum(row["customers"] for row in rfm.data["segments"]) == 3

    cohorts = client.get(f"/api/stores/{store.pk}/insights/cohorts/")
    assert cohorts.status_code == 200
    assert "2026-01-01" in cohorts.data["matrix"]  # January acquisition cohort

    # Paid insights stay locked server-side for the free plan.
    assert client.get(f"/api/stores/{store.pk}/insights/churn/").status_code == 403
    assert client.get(f"/api/stores/{store.pk}/insights/cycles/").status_code == 403


def test_paid_tier_journey_ai_query_and_campaign_export(
    make_tenant, media_tmp, monkeypatch
):
    _, _, store, client = make_tenant(plan=PlanTier.PAID)
    run_upload_flow(client, store)

    # Fake only the external boundaries: LLM + read-only SQL executor.
    monkeypatch.setattr(
        llm, "generate", lambda prompt, model=None: '["Oi {primeiro_nome}!", "b", "c"]'
    )
    monkeypatch.setattr(
        "ai.text2sql.generate_sql",
        lambda q: "SELECT segment, COUNT(*) AS n FROM analytics_rfm GROUP BY segment",
    )
    monkeypatch.setattr(
        "ai.text2sql.execute_scoped",
        lambda store_id, sql: (["segment", "n"], [["champions", 2]]),
    )

    ask = client.post(
        f"/api/stores/{store.pk}/ai/ask/",
        {"question": "quantos clientes por segmento?"},
        format="json",
    )
    assert ask.status_code == 200
    assert ask.data["columns"] == ["segment", "n"]
    assert "analytics_rfm" in ask.data["sql"]

    copy = client.post(
        f"/api/stores/{store.pk}/ai/campaign-copy/",
        {"segment": "champions", "offer": "10% off", "tone": "amigável"},
        format="json",
    )
    assert copy.status_code == 201
    copy_id = copy.data["id"]

    export = client.get(
        f"/api/stores/{store.pk}/activation/export/",
        {"segment": "champions", "channel": "whatsapp", "copy_id": copy_id},
    )
    assert export.status_code == 200
    assert "targets" in export.data
    # Customers without a phone are reported, never silently dropped.
    assert "skipped" in export.data
