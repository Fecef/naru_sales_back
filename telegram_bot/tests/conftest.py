import pytest

from telegram_bot import client


@pytest.fixture
def outbox(monkeypatch):
    """Captures outbound bot calls instead of hitting the Telegram API."""
    sent = {"messages": [], "actions": [], "callbacks": []}

    monkeypatch.setattr(
        client,
        "send_message",
        lambda chat_id, text, reply_markup=None: sent["messages"].append(
            {"chat_id": chat_id, "text": text, "reply_markup": reply_markup}
        ),
    )
    monkeypatch.setattr(
        client,
        "send_chat_action",
        lambda chat_id, action="typing": sent["actions"].append((chat_id, action)),
    )
    monkeypatch.setattr(
        client,
        "answer_callback_query",
        lambda callback_query_id, text="": sent["callbacks"].append(text),
    )
    return sent


def message_update(chat_id: int, text: str, update_id: int = 1, username: str = "merchant"):
    return {
        "update_id": update_id,
        "message": {
            "chat": {"id": chat_id, "type": "private", "username": username},
            "text": text,
        },
    }


def callback_update(chat_id: int, data: str, update_id: int = 1):
    return {
        "update_id": update_id,
        "callback_query": {
            "id": "cb-1",
            "data": data,
            "message": {"chat": {"id": chat_id, "type": "private"}},
        },
    }
