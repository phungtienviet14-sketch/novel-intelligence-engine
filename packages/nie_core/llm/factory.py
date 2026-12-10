"""Build the configured LLM client."""

from __future__ import annotations

from nie_core.config import Settings
from nie_core.llm.mock import MockLlm
from nie_core.llm.openai_compat import OpenAICompatClient
from nie_core.llm.types import LlmClient, LlmFatalError


def make_client(settings: Settings) -> LlmClient:
    if settings.llm_provider == "mock":
        return MockLlm()
    key = settings.llm_api_key.get_secret_value().strip() if settings.llm_api_key else ""
    if not key:
        raise LlmFatalError("Chưa đặt NIE_LLM_API_KEY trong .env (và khởi động lại api/worker).")
    return OpenAICompatClient(
        settings.llm_base_url,
        key,
        thinking=settings.llm_thinking,
        timeout=settings.llm_timeout_seconds,
    )
