import json

import pytest
from django.core.cache import cache

from telegram_bot import views

pytestmark = pytest.mark.django_db

URL = "/api/telegram/webhook/"
HEADER = "HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN"


@pytest.fixture
def webhook_env(settings, monkeypatch):
    settings.TELEGRAM_WEBHOOK_SECRET = "hook-secret"
    cache.clear()
    enqueued = []
    monkeypatch.setattr(views.handle_update, "delay", lambda update: enqueued.append(update))
    return enqueued


def post_update(client, update, secret="hook-secret"):
    return client.post(
        URL, data=json.dumps(update), content_type="application/json", **{HEADER: secret}
    )


def test_wrong_secret_rejected(api_client, webhook_env):
    response = post_update(api_client, {"update_id": 1}, secret="wrong")
    assert response.status_code == 403
    assert webhook_env == []


def test_unconfigured_secret_rejects_everything(api_client, settings, webhook_env):
    settings.TELEGRAM_WEBHOOK_SECRET = ""
    response = post_update(api_client, {"update_id": 1}, secret="")
    assert response.status_code == 403
    assert webhook_env == []


def test_valid_update_enqueued(api_client, webhook_env):
    update = {"update_id": 42, "message": {"chat": {"id": 1}, "text": "oi"}}
    response = post_update(api_client, update)
    assert response.status_code == 200
    assert webhook_env == [update]


def test_duplicate_update_processed_once(api_client, webhook_env):
    update = {"update_id": 43, "message": {"chat": {"id": 1}, "text": "oi"}}
    assert post_update(api_client, update).status_code == 200
    assert post_update(api_client, update).status_code == 200  # ack, but dropped
    assert len(webhook_env) == 1


def test_malformed_body_rejected(api_client, webhook_env):
    response = api_client.post(
        URL, data="not-json", content_type="application/json", **{HEADER: "hook-secret"}
    )
    assert response.status_code == 400
    assert webhook_env == []
