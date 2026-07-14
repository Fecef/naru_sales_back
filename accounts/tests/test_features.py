import pytest

from accounts.features import Feature, FeatureNotAvailable, require_feature, store_has_feature
from accounts.models import PlanTier
from accounts.serializers import mask_cpf

pytestmark = pytest.mark.django_db


def test_free_plan_has_rfm_and_cohorts_only_core(make_tenant):
    _, org, store, _ = make_tenant(plan=PlanTier.FREE)
    assert store_has_feature(store, Feature.RFM)
    assert store_has_feature(store, Feature.COHORTS)
    assert not store_has_feature(store, Feature.TEXT_TO_SQL)
    assert not store_has_feature(store, Feature.ACTIVATION)


def test_paid_plan_unlocks_ai(make_tenant):
    _, org, store, _ = make_tenant(plan=PlanTier.PAID)
    assert store_has_feature(store, Feature.TEXT_TO_SQL)
    assert store_has_feature(store, Feature.PREDICTIVE_CHURN)
    assert not store_has_feature(store, Feature.BRANDING)


def test_white_label_unlocks_branding(make_tenant):
    _, org, store, _ = make_tenant(plan=PlanTier.WHITE_LABEL)
    assert store_has_feature(store, Feature.BRANDING)
    assert store_has_feature(store, Feature.MULTI_STORE)


def test_require_feature_raises_for_gated_task(make_tenant):
    _, _, store, _ = make_tenant(plan=PlanTier.FREE)
    with pytest.raises(FeatureNotAvailable):
        require_feature(store, Feature.CAMPAIGN_COPY)


def test_branding_endpoint_gated_by_plan(make_tenant):
    _, _, free_store, free_client = make_tenant(email="free@example.com", plan=PlanTier.FREE)
    response = free_client.put(
        f"/api/auth/stores/{free_store.pk}/branding/",
        {"primary_color": "#ff0000"},
        format="json",
    )
    assert response.status_code == 403

    _, _, wl_store, wl_client = make_tenant(email="wl@example.com", plan=PlanTier.WHITE_LABEL)
    response = wl_client.put(
        f"/api/auth/stores/{wl_store.pk}/branding/",
        {"primary_color": "#ff0000", "product_name": "AgencyBrand"},
        format="json",
    )
    assert response.status_code == 200
    assert response.data["branding"]["product_name"] == "AgencyBrand"


def test_upgrade_unlocks_without_reauth(make_tenant):
    user, org, store, client = make_tenant(plan=PlanTier.FREE)
    org.plan = PlanTier.PAID
    org.save()
    response = client.get(f"/api/auth/stores/{store.pk}/features/")
    assert "text_to_sql" in response.data["features"]


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("123.456.789-09", "***.***.***-09"),
        ("12345678909", "***.***.***-09"),
        ("123", "***"),
        (None, None),
        ("", ""),
    ],
)
def test_mask_cpf(raw, expected):
    assert mask_cpf(raw) == expected
