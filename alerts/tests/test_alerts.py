import pytest

from ai.models import Anomaly
from alerts.engine import evaluate_alerts
from alerts.models import AlertRule, TriggeredAlert
from insights.engines import run_all

pytestmark = pytest.mark.django_db

# 3 customers, only x repeats -> repurchase rate 33.33%.
# y is quiet long past its 20d cycle -> at-risk/churned.
SPEC = [
    ("x", 0, [("CAFE", 1, 40)]),
    ("x", 30, [("CAFE", 1, 40)]),
    ("y", 40, [("VINHO", 1, 300)]),
    ("y", 60, [("VINHO", 1, 300)]),
    ("z", 120, [("CAFE", 1, 40)]),
]


@pytest.fixture
def dataset(make_dataset):
    store, version, client = make_dataset(SPEC, plan="free")
    run_all(version.pk)
    return store, version, client


def test_kpi_threshold_alert_fires_with_observed_value(dataset):
    store, _, _ = dataset
    rule = AlertRule.objects.create(
        store=store, metric="repurchase_rate", comparator="below", threshold=80
    )
    assert evaluate_alerts(store) == 1
    alert = TriggeredAlert.objects.get(rule=rule)
    assert alert.observed == pytest.approx(66.67)  # x and y repeat; z doesn't
    assert alert.threshold == 80
    assert "abaixo de 80" in alert.message


def test_alert_does_not_fire_when_condition_unmet(dataset):
    store, _, _ = dataset
    AlertRule.objects.create(
        store=store, metric="repurchase_rate", comparator="below", threshold=10
    )
    assert evaluate_alerts(store) == 0


def test_alert_deduplicated_per_day(dataset):
    store, _, _ = dataset
    AlertRule.objects.create(
        store=store, metric="repurchase_rate", comparator="below", threshold=80
    )
    assert evaluate_alerts(store) == 1
    assert evaluate_alerts(store) == 0
    assert TriggeredAlert.objects.filter(store=store).count() == 1


def test_at_risk_count_alert(dataset):
    store, _, _ = dataset
    AlertRule.objects.create(
        store=store, metric="at_risk_count", comparator="above", threshold=0
    )
    created = evaluate_alerts(store)
    # y (and possibly x) are past their expected interval at the reference date.
    assert created == 1
    alert = TriggeredAlert.objects.get(store=store)
    assert alert.observed >= 1


def test_anomaly_alert_with_subject_filter(dataset):
    store, _, _ = dataset
    Anomaly.objects.create(
        store=store,
        subject_type="sku",
        subject="CAFE",
        period_start="2026-06-22",
        period_end="2026-06-28",
        observed=10,
        baseline=100,
        z_score=-4.2,
        direction="down",
    )
    AlertRule.objects.create(
        store=store,
        metric="anomaly_count",
        comparator="above",
        threshold=0,
        subject="cafe",
    )
    AlertRule.objects.create(
        store=store,
        metric="anomaly_count",
        comparator="above",
        threshold=0,
        subject="vinho",
    )
    assert evaluate_alerts(store) == 1  # only the CAFE rule matches


def test_alert_api_crud_and_manual_evaluation(dataset):
    store, _, client = dataset
    response = client.post(
        f"/api/stores/{store.pk}/alerts/rules/",
        {"metric": "repurchase_rate", "comparator": "below", "threshold": 80},
        format="json",
    )
    assert response.status_code == 201
    rule_id = response.data["id"]

    response = client.post(f"/api/stores/{store.pk}/alerts/triggered/")
    assert response.status_code == 200
    assert response.data["created"] == 1

    response = client.get(f"/api/stores/{store.pk}/alerts/triggered/")
    assert len(response.data["alerts"]) == 1
    assert response.data["alerts"][0]["observed"] == pytest.approx(66.67)

    response = client.delete(f"/api/stores/{store.pk}/alerts/rules/{rule_id}/")
    assert response.status_code == 204
    assert not AlertRule.objects.filter(pk=rule_id).exists()


def test_invalid_rule_rejected(dataset):
    store, _, client = dataset
    response = client.post(
        f"/api/stores/{store.pk}/alerts/rules/",
        {"metric": "nope", "comparator": "below", "threshold": 1},
        format="json",
    )
    assert response.status_code == 400


def test_cross_tenant_rules_hidden(dataset, make_tenant):
    store, _, _ = dataset
    AlertRule.objects.create(
        store=store, metric="repurchase_rate", comparator="below", threshold=80
    )
    _, _, other_store, other_client = make_tenant()
    response = other_client.get(f"/api/stores/{store.pk}/alerts/rules/")
    assert response.status_code == 404
