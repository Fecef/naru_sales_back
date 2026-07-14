import pytest

from insights.engines import run_all

pytestmark = pytest.mark.django_db

SPEC = [
    ("a", 0, [("CAFE", 1, 40), ("FILTRO", 1, 10)]),
    ("a", 30, [("CAFE", 1, 40)]),
    ("b", 10, [("CAFE", 1, 40)]),
]


def test_free_plan_gets_rfm_cohorts_kpis_but_not_paid_insights(make_dataset):
    store, version, client = make_dataset(SPEC, plan="free")
    run_all(version.pk)
    base = f"/api/stores/{store.pk}/insights"
    assert client.get(f"{base}/kpis/").status_code == 200
    assert client.get(f"{base}/rfm/").status_code == 200
    assert client.get(f"{base}/cohorts/").status_code == 200
    for gated in ("cycles", "basket", "ltv", "churn"):
        assert client.get(f"{base}/{gated}/").status_code == 403, gated


def test_paid_plan_gets_all_insights(make_dataset):
    store, version, client = make_dataset(SPEC, plan="paid")
    run_all(version.pk)
    base = f"/api/stores/{store.pk}/insights"
    for endpoint in ("kpis", "rfm", "cohorts", "cycles", "basket", "ltv", "churn"):
        assert client.get(f"{base}/{endpoint}/").status_code == 200, endpoint


def test_kpis_reflect_fixture(make_dataset):
    store, version, client = make_dataset(SPEC, plan="free")
    run_all(version.pk)
    kpis = client.get(f"/api/stores/{store.pk}/insights/kpis/").data
    assert kpis["customers"] == 2
    assert kpis["repeat_customers"] == 1
    assert kpis["repurchase_rate"] == 0.5


def test_no_data_state_before_first_upload(make_tenant):
    _, _, store, client = make_tenant()
    response = client.get(f"/api/stores/{store.pk}/insights/kpis/")
    assert response.status_code == 200
    assert response.data["status"] == "no_data"


def test_rfm_customers_cpf_masked(make_dataset):
    from ingestion.models import Customer

    store, version, client = make_dataset(SPEC, plan="free")
    Customer.objects.filter(dataset_version=version).update(cpf="52998224725")
    run_all(version.pk)
    data = client.get(f"/api/stores/{store.pk}/insights/rfm/customers/").data
    assert data["customers"]
    for customer in data["customers"]:
        assert customer["cpf"] == "***.***.***-25"
