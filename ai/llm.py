"""Single entry point for LLM calls (LangChain + Google GenAI).

Everything AI-related funnels through `generate` so plan gating, quotas,
and tests (which monkeypatch this module) have one choke point.
"""

from django.conf import settings


class LLMNotConfigured(Exception):
    pass


def _client(model: str):
    if not settings.GOOGLE_GENAI_API_KEY:
        raise LLMNotConfigured("GOOGLE_GENAI_API_KEY is not set.")
    from langchain_google_genai import ChatGoogleGenerativeAI

    return ChatGoogleGenerativeAI(
        model=model, google_api_key=settings.GOOGLE_GENAI_API_KEY, temperature=0.4
    )


def generate(prompt: str, *, model: str | None = None) -> str:
    """One-shot text generation. Raises LLMNotConfigured without a key."""
    client = _client(model or settings.GENAI_MODEL_FAST)
    response = client.invoke(prompt)
    return response.content if isinstance(response.content, str) else str(response.content)
