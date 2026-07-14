import pytest

from ai.anomaly import detect_anomalies
from ai.churn_model import train_and_score
from ai.models import Anomaly

pytestmark = pytest.mark.django_db


def test_anomaly_detected_on_sales_collapse(make_dataset):
    # Stable ~100/week for 9 weeks, then one near-zero week.
    spec = []
    for week in range(9):
        spec.append((f"w{week}", week * 7, [("CAFE", 1, 100)]))
    spec.append(("w9", 63, [("CAFE", 1, 2)]))  # same week bucket boundary safe
    # Put the crash clearly in its own later week:
    spec.append(("w10", 70, [("CAFE", 1, 2)]))
    store, version, _ = make_dataset(spec)
    detect_anomalies(store)
    anomalies = Anomaly.objects.filter(store=store, direction="down")
    assert anomalies.exists()
    anomaly = anomalies.first()
    assert anomaly.summary  # deterministic fallback text without LLM key
    # Re-running must not duplicate (unique per store/subject/period).
    before = Anomaly.objects.filter(store=store).count()
    detect_anomalies(store)
    assert Anomaly.objects.filter(store=store).count() == before


def test_churn_model_falls_back_below_minimum(make_dataset, settings):
    settings.CHURN_MODEL_MIN_CUSTOMERS = 500
    store, version, _ = make_dataset(
        [("a", 0, [("X", 1, 10)]), ("a", 30, [("X", 1, 10)]), ("b", 5, [("X", 1, 10)])]
    )
    assert train_and_score(version) == "rules"


def test_churn_model_trains_with_enough_customers(make_dataset, settings):
    settings.CHURN_MODEL_MIN_CUSTOMERS = 10
    # 20 repeat customers over ~8 months; half go quiet before the 90-day
    # holdout window, half keep buying into it.
    spec = []
    for i in range(10):  # churners: last purchase long before holdout
        spec.append((f"ch{i}", 0 + i, [("X", 1, 10)]))
        spec.append((f"ch{i}", 40 + i, [("X", 1, 10)]))
    for i in range(10):  # retained: purchases continuing into the holdout
        spec.append((f"re{i}", 0 + i, [("X", 1, 10)]))
        spec.append((f"re{i}", 80 + i, [("X", 1, 10)]))
        spec.append((f"re{i}", 160 + i, [("X", 1, 10)]))
        spec.append((f"re{i}", 230 + i, [("X", 1, 10)]))
    store, version, _ = make_dataset(spec)
    method = train_and_score(version)
    assert method == "model"
    from ai.models import ChurnPrediction

    predictions = ChurnPrediction.objects.filter(dataset_version=version)
    assert predictions.exists()
    assert set(predictions.values_list("method", flat=True)) == {"model"}


def test_churn_predictions_endpoint_reports_method(make_dataset, settings):
    settings.CHURN_MODEL_MIN_CUSTOMERS = 500
    store, version, client = make_dataset(
        [("a", 0, [("X", 1, 10)]), ("a", 30, [("X", 1, 10)])], plan="paid"
    )
    from insights.engines import run_all

    run_all(version.pk)
    response = client.get(f"/api/stores/{store.pk}/ai/churn-predictions/")
    assert response.status_code == 200
    assert response.data["method"] == "rules"
    assert all(s["method"] == "rules" for s in response.data["scores"])
