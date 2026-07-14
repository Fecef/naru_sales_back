import datetime as dt

import pytest
from django.utils import timezone

from telegram_bot.models import TelegramLink, TelegramLinkCode

pytestmark = pytest.mark.django_db


def test_issue_and_redeem_round_trip(make_tenant):
    user, _, _, _ = make_tenant()
    code = TelegramLinkCode.issue_for(user)
    assert len(code.code) == 8

    redeemed = TelegramLinkCode.redeem(code.code.lower())  # case-insensitive
    assert redeemed is not None
    assert redeemed.user == user
    assert redeemed.used_at is not None


def test_code_is_single_use(make_tenant):
    user, _, _, _ = make_tenant()
    code = TelegramLinkCode.issue_for(user)
    assert TelegramLinkCode.redeem(code.code) is not None
    assert TelegramLinkCode.redeem(code.code) is None


def test_expired_code_rejected(make_tenant):
    user, _, _, _ = make_tenant()
    code = TelegramLinkCode.issue_for(user)
    code.expires_at = timezone.now() - dt.timedelta(seconds=1)
    code.save(update_fields=["expires_at"])
    assert TelegramLinkCode.redeem(code.code) is None


def test_unknown_code_rejected(db):
    assert TelegramLinkCode.redeem("DEADBEEF") is None


def test_active_for_chat_ignores_revoked(make_tenant):
    user, _, store, _ = make_tenant()
    link = TelegramLink.objects.create(user=user, chat_id=123, active_store=store)
    assert TelegramLink.active_for_chat(123) == link

    link.revoke()
    assert TelegramLink.active_for_chat(123) is None
    assert link.revoked_at is not None
