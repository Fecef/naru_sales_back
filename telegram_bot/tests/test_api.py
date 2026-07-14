import pytest

from telegram_bot.models import TelegramLink, TelegramLinkCode

pytestmark = pytest.mark.django_db


def test_link_code_issuance(make_tenant, settings):
    settings.TELEGRAM_BOT_USERNAME = "naru_sales_bot"
    _, _, _, client = make_tenant()

    response = client.post("/api/telegram/link-codes/")

    assert response.status_code == 201
    assert len(response.data["code"]) == 8
    assert response.data["deep_link"] == f"https://t.me/naru_sales_bot?start={response.data['code']}"
    assert TelegramLinkCode.objects.filter(code=response.data["code"]).exists()


def test_link_code_requires_auth(api_client):
    assert api_client.post("/api/telegram/link-codes/").status_code == 401


def test_links_listing_scoped_to_owner(make_tenant):
    user_a, _, store_a, client_a = make_tenant(email="a@example.com")
    user_b, _, store_b, _ = make_tenant(email="b@example.com")
    TelegramLink.objects.create(user=user_a, chat_id=1, active_store=store_a)
    TelegramLink.objects.create(user=user_b, chat_id=2, active_store=store_b)

    response = client_a.get("/api/telegram/links/")

    assert response.status_code == 200
    assert len(response.data["links"]) == 1
    assert response.data["links"][0]["active_store"] == store_a.name


def test_revocation_stops_chat_resolution(make_tenant):
    user, _, store, client = make_tenant()
    link = TelegramLink.objects.create(user=user, chat_id=9, active_store=store)

    response = client.delete(f"/api/telegram/links/{link.pk}/")

    assert response.status_code == 204
    assert TelegramLink.active_for_chat(9) is None


def test_cannot_revoke_another_users_link(make_tenant):
    user_a, _, store_a, _ = make_tenant(email="a@example.com")
    _, _, _, client_b = make_tenant(email="b@example.com")
    link = TelegramLink.objects.create(user=user_a, chat_id=1, active_store=store_a)

    assert client_b.delete(f"/api/telegram/links/{link.pk}/").status_code == 404
    assert TelegramLink.active_for_chat(1) is not None
