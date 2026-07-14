import re

import pytest
from django.core import mail

from accounts.models import Membership, Organization, Store, User

pytestmark = pytest.mark.django_db


def register(api_client, email="new@example.com"):
    return api_client.post(
        "/api/auth/register/",
        {
            "email": email,
            "password": "very-str0ng-pass!",
            "organization_name": "Loja Teste",
        },
        format="json",
    )


def test_register_creates_user_org_store_and_sends_verification(api_client):
    response = register(api_client)
    assert response.status_code == 201
    user = User.objects.get(email="new@example.com")
    assert not user.email_verified
    org = Organization.objects.get(name="Loja Teste")
    assert Membership.objects.filter(user=user, organization=org, role="owner").exists()
    assert Store.objects.filter(organization=org).count() == 1
    assert len(mail.outbox) == 1


def test_login_blocked_until_verified_then_allowed(api_client):
    register(api_client)
    login = api_client.post(
        "/api/auth/login/",
        {"email": "new@example.com", "password": "very-str0ng-pass!"},
        format="json",
    )
    assert login.status_code == 400

    token_match = re.search(r"token=([\w:.\-_]+)", mail.outbox[0].body)
    assert token_match
    verify = api_client.post(
        "/api/auth/verify-email/", {"token": token_match.group(1)}, format="json"
    )
    assert verify.status_code == 200

    login = api_client.post(
        "/api/auth/login/",
        {"email": "new@example.com", "password": "very-str0ng-pass!"},
        format="json",
    )
    assert login.status_code == 200
    assert "token" in login.data


def test_invalid_verification_token_rejected(api_client):
    response = api_client.post("/api/auth/verify-email/", {"token": "garbage"}, format="json")
    assert response.status_code == 400


def test_logout_invalidates_token(make_tenant):
    user, org, store, client = make_tenant()
    assert client.get("/api/auth/me/").status_code == 200
    client.post("/api/auth/logout/")
    assert client.get("/api/auth/me/").status_code == 401
