import pytest

from ai.models import Recommendation
from ai.recommend import compute_recommendations

pytestmark = pytest.mark.django_db

# c1..c4 buy A+B together; c5 buys only A -> B should be c5's top pick.
SPEC = [
    ("c1", 0, [("A", 1, 10), ("B", 1, 10)]),
    ("c2", 1, [("A", 1, 10), ("B", 1, 10)]),
    ("c3", 2, [("A", 1, 10), ("B", 1, 10)]),
    ("c4", 3, [("A", 1, 10), ("B", 1, 10)]),
    ("c5", 4, [("A", 1, 10)]),
    ("c6", 5, [("C", 1, 10)]),
]


def test_cf_ranks_co_purchased_product_first(make_dataset):
    store, version, _ = make_dataset(SPEC)
    count = compute_recommendations(version)
    assert count > 0
    from ingestion.models import Customer

    c5 = Customer.objects.get(dataset_version=version, name="Customer c5")
    top = Recommendation.objects.get(dataset_version=version, customer=c5, rank=1)
    assert top.product.sku == "B"
    assert top.support_stats["co_purchase_rate"] == 0.8  # 4 of 5 A-buyers buy B


def test_cf_is_deterministic_and_idempotent(make_dataset):
    store, version, _ = make_dataset(SPEC)
    compute_recommendations(version)
    first = list(
        Recommendation.objects.filter(dataset_version=version)
        .order_by("customer_id", "rank")
        .values_list("customer_id", "product__sku", "score")
    )
    compute_recommendations(version)
    second = list(
        Recommendation.objects.filter(dataset_version=version)
        .order_by("customer_id", "rank")
        .values_list("customer_id", "product__sku", "score")
    )
    assert first == second


def test_never_recommends_owned_product(make_dataset):
    store, version, _ = make_dataset(SPEC)
    compute_recommendations(version)
    from ingestion.models import Customer

    c1 = Customer.objects.get(dataset_version=version, name="Customer c1")
    skus = set(
        Recommendation.objects.filter(dataset_version=version, customer=c1).values_list(
            "product__sku", flat=True
        )
    )
    assert "A" not in skus and "B" not in skus
