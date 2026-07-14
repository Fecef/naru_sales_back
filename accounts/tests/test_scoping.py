import pytest

pytestmark = pytest.mark.django_db


def test_member_sees_own_store_features(make_tenant):
    user, org, store, client = make_tenant()
    response = client.get(f"/api/auth/stores/{store.pk}/features/")
    assert response.status_code == 200
    assert response.data["store"] == store.pk


def test_cross_tenant_store_access_denied(make_tenant):
    _, _, store_a, client_a = make_tenant(email="a@example.com")
    _, _, store_b, _ = make_tenant(email="b@example.com")
    response = client_a.get(f"/api/auth/stores/{store_b.pk}/features/")
    # Behaves like a nonexistent store: no data, no existence leak.
    assert response.status_code == 404


def test_anonymous_denied(api_client, make_tenant):
    _, _, store, _ = make_tenant()
    response = api_client.get(f"/api/auth/stores/{store.pk}/features/")
    assert response.status_code == 401
