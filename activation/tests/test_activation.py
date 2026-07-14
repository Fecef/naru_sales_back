import json

import pytest

from activation import tasks
from activation.engine import discount_targets, evaluate_triggers, next_best_actions
from activation.models import ActionEvent, TriggerType, Webhook
from insights.engines import run_all

pytestmark = pytest.mark.django_db

# x: heavy repeat buyer of CAFE every 30d, last purchase 30d before reference
#    -> inside the repurchase window (0.8..1.3 x 30 = 24..39 days).
# y: high spender gone quiet (last purchase 60d before reference, cycle 20d)
#    -> churned/at-risk territory.
# z: fresh customer, active.
SPEC = [
    ("x", 0, [("CAFE", 1, 40)]),
    ("x", 30, [("CAFE", 1, 40)]),
    ("x", 60, [("CAFE", 1, 40)]),
    ("x", 90, [("CAFE", 1, 40)]),
    ("y", 40, [("VINHO", 1, 300)]),
    ("y", 60, [("VINHO", 1, 300)]),
    ("z", 120, [("CAFE", 1, 40)]),
]


@pytest.fixture
def activated(make_dataset, settings):
    settings.REPURCHASE_MIN_INTERVALS = 3
    store, version, client = make_dataset(SPEC, plan="paid")
    run_all(version.pk)
    return store, version, client


def test_repurchase_window_trigger_fires_once(activated):
    store, version, client = activated
    created_first = evaluate_triggers(store)
    assert created_first > 0
    window_events = ActionEvent.objects.filter(
        store=store, trigger=TriggerType.REPURCHASE_WINDOW
    )
    assert window_events.filter(customer__name="Customer x").exists()

    # Daily re-run: idempotent, nothing refires for the same window.
    created_second = evaluate_triggers(store)
    assert created_second == 0


def test_churn_trigger_created_for_quiet_customer(activated):
    store, _, _ = activated
    evaluate_triggers(store)
    assert ActionEvent.objects.filter(
        store=store,
        trigger=TriggerType.CHURN_THRESHOLD,
        customer__name="Customer y",
    ).exists()


def test_next_best_actions_prioritize_at_risk_high_ltv(activated):
    store, _, _ = activated
    evaluate_triggers(store)
    actions = next_best_actions(store)
    assert actions
    top = actions[0]
    # y has the highest LTV (600) and is at risk -> retention tops the list.
    assert top["customer_name"] == "Customer y"
    assert top["action"] in ("retention_discount", "winback_message")
    assert top["signals"]["ltv"] == 600.0


def test_discounts_limited_to_at_risk_high_ltv(activated):
    store, _, _ = activated
    targets = discount_targets(store, percentile=50, depth_percent=15)
    names = {t["customer_name"] for t in targets}
    assert "Customer z" not in names  # active customer never gets a discount
    for target in targets:
        assert target["discount_percent"] == 15


def test_whatsapp_export_shapes_payload(activated):
    from ingestion.models import Customer

    store, version, client = activated
    Customer.objects.filter(dataset_version=version).update(phone="+5511988887777")
    response = client.get(
        f"/api/stores/{store.pk}/activation/export/",
        {"segment": "champions", "channel": "whatsapp", "message": "Oi {primeiro_nome}!"},
    )
    assert response.status_code == 200
    for target in response.data["targets"]:
        assert target["to"] == "+5511988887777"
        assert target["messaging_product"] == "whatsapp"
        assert "{primeiro_nome}" not in target["text"]["body"]


def test_activation_gated_for_free_plan(make_dataset):
    store, version, client = make_dataset([("a", 0, [("X", 1, 10)])], plan="free")
    response = client.get(f"/api/stores/{store.pk}/activation/actions/")
    assert response.status_code == 403


def test_webhook_registration_and_signed_delivery(activated, monkeypatch):
    store, _, client = activated
    response = client.put(
        f"/api/stores/{store.pk}/activation/webhook/",
        {"url": "https://example.com/hook"},
        format="json",
    )
    assert response.status_code in (200, 201)
    secret = response.data["secret"]

    evaluate_triggers(store)
    sent = {}

    def fake_post(url, body, signature):
        sent["url"] = url
        sent["body"] = body
        sent["signature"] = signature

    monkeypatch.setattr(tasks, "post_webhook", fake_post)
    tasks.deliver_pending_events(store.pk)

    assert sent["url"] == "https://example.com/hook"
    assert sent["signature"] == tasks.sign_payload(secret, sent["body"])
    events = json.loads(sent["body"])["events"]
    assert events
    # Delivered events are marked and not re-sent.
    assert not ActionEvent.objects.filter(
        store=store, delivered_at__isnull=True
    ).exists()
