"""Engine unit tests with hand-computed expected values on small fixtures."""

import pytest

from insights.engines import run_all
from insights.engines.frames import load_frames
from insights.engines import basket, churn, cohorts, cycles, rfm
from insights.models import ChurnLevel, CustomerLTV, CycleStatus

pytestmark = pytest.mark.django_db


def test_cohort_retention_matrix(make_dataset):
    # Jan cohort: A and B. A returns in Feb; B does not. Feb cohort: C.
    store, version, _ = make_dataset(
        [
            ("a", 5, [("SKU1", 1, 10)]),
            ("b", 10, [("SKU1", 1, 10)]),
            ("a", 36, [("SKU1", 1, 10)]),  # Feb (day 36 = Feb 6)
            ("c", 40, [("SKU1", 1, 10)]),
        ]
    )
    cells = {
        (c.cohort_month.month, c.month_offset): c
        for c in cohorts.compute(load_frames(version))
    }
    assert cells[(1, 0)].cohort_size == 2
    assert cells[(1, 0)].retention == 1.0
    assert cells[(1, 1)].retained == 1
    assert cells[(1, 1)].retention == 0.5
    assert cells[(2, 0)].cohort_size == 1
    assert (2, 1) not in cells


def test_repurchase_cycle_median_and_insufficient(make_dataset, settings):
    settings.REPURCHASE_MIN_INTERVALS = 3
    # CAFE bought by A on days 0,30,60,90 -> intervals 30,30,30 (median 30).
    # FILTRO bought twice -> 1 interval -> insufficient.
    store, version, _ = make_dataset(
        [
            ("a", 0, [("CAFE", 1, 40)]),
            ("a", 30, [("CAFE", 1, 40)]),
            ("a", 60, [("CAFE", 1, 40)]),
            ("a", 90, [("CAFE", 1, 40)]),
            ("b", 0, [("FILTRO", 1, 10)]),
            ("b", 45, [("FILTRO", 1, 10)]),
        ]
    )
    rows = {r.product.sku: r for r in cycles.compute(load_frames(version))}
    assert rows["CAFE"].status == CycleStatus.OK
    assert rows["CAFE"].median_days == 30.0
    assert rows["CAFE"].intervals_count == 3
    assert rows["FILTRO"].status == CycleStatus.INSUFFICIENT
    assert rows["FILTRO"].median_days is None


def test_basket_rules_support_confidence_lift(make_dataset, settings):
    settings.BASKET_MIN_SUPPORT = 0.1
    settings.BASKET_MIN_CONFIDENCE = 0.5
    settings.BASKET_MIN_LIFT = 1.2
    # 10 orders: 6x {A,B}, 2x {A}, 2x {C}.
    # support(A->B)=0.6, confidence=6/8=0.75, lift=0.75/0.6=1.25.
    spec = []
    for i in range(6):
        spec.append((f"c{i}", i, [("A", 1, 10), ("B", 1, 10)]))
    for i in range(6, 8):
        spec.append((f"c{i}", i, [("A", 1, 10)]))
    for i in range(8, 10):
        spec.append((f"c{i}", i, [("C", 1, 10)]))
    store, version, _ = make_dataset(spec)
    rules = {
        (tuple(r.antecedents), tuple(r.consequents)): r
        for r in basket.compute(load_frames(version))
    }
    rule = rules[(("A",), ("B",))]
    assert rule.support == 0.6
    assert rule.confidence == 0.75
    assert rule.lift == 1.25


def test_basket_no_multi_item_orders_returns_empty(make_dataset):
    store, version, _ = make_dataset(
        [("a", 0, [("A", 1, 10)]), ("b", 1, [("B", 1, 10)])]
    )
    assert basket.compute(load_frames(version)) == []


def test_churn_levels_and_fallback_chain(make_dataset, settings):
    settings.CHURN_AT_RISK_MULTIPLIER = 1.5
    settings.CHURN_CHURNED_MULTIPLIER = 3.0
    # Reference date = day 100 (latest order in the store, by customer "y").
    # x: orders on day 0 and 30 -> personal cycle 30d; 70 days since last.
    #    70 > 1.5*30 (at risk) but < 3*30 (not churned).
    # y: single order on day 100 -> no personal cycle, different SKU with no
    #    intervals -> store median (30d) fallback; 0 days since -> active.
    store, version, _ = make_dataset(
        [
            ("x", 0, [("CAFE", 1, 40)]),
            ("x", 30, [("CAFE", 1, 40)]),
            ("y", 100, [("CHA", 1, 20)]),
        ]
    )
    risks = {r.customer.name: r for r in churn.compute(load_frames(version))}
    x = risks["Customer x"]
    assert x.level == ChurnLevel.AT_RISK
    assert x.basis == "personal"
    assert x.expected_interval_days == 30.0
    assert x.days_since_last == 70
    y = risks["Customer y"]
    assert y.level == ChurnLevel.ACTIVE
    assert y.basis == "store"
    assert y.expected_interval_days == 30.0


def test_rfm_extremes(make_dataset):
    # 5 customers with strictly increasing recency/frequency/monetary.
    spec = []
    for i, key in enumerate(["c1", "c2", "c3", "c4", "c5"]):
        # ci places i+1 orders, most recent one later for higher i.
        for j in range(i + 1):
            spec.append((key, 10 * i + j, [("SKU", 1, 10 * (i + 1))]))
    store, version, _ = make_dataset(spec)
    scores = {s.customer.name: s for s in rfm.compute(load_frames(version))}
    best = scores["Customer c5"]
    worst = scores["Customer c1"]
    assert (best.recency, best.frequency, best.monetary) == (5, 5, 5)
    assert best.segment == "champions"
    assert worst.recency == 1 and worst.frequency == 1
    assert worst.segment == "lost"


def test_run_all_persists_ltv_and_is_idempotent(make_dataset):
    store, version, _ = make_dataset(
        [("a", 0, [("A", 2, 50)]), ("a", 20, [("A", 1, 25)]), ("b", 5, [("B", 1, 30)])]
    )
    run_all(version.pk)
    run_all(version.pk)  # idempotent: recompute replaces, never duplicates
    ltv = {l.customer.name: float(l.ltv) for l in CustomerLTV.objects.filter(dataset_version=version)}
    assert ltv == {"Customer a": 75.0, "Customer b": 30.0}
