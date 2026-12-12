"""Minimal OpenAI-compatible chat client (works with DeepSeek). One call, one request.

Never logs or raises prompts, keys or response bodies.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from urllib.parse import urlparse

import httpx

from nie_core.llm.types import LlmFatalError, LlmResult, LlmTransientError, clean_model_text

_REFUSED = {408, 409, 425, 429}  # retryable, and turned away before the model ran
# httpx raises these before a byte of the request is sent
_NEVER_SENT = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.PoolTimeout,
    httpx.UnsupportedProtocol,
    httpx.InvalidURL,
)
_FATAL_HINT = {
    400: "yêu cầu không hợp lệ",
    401: "khóa API không hợp lệ",
    402: "tài khoản hết số dư",
    403: "bị từ chối quyền truy cập",
    404: "sai base URL hoặc tên model",
    422: "tham số không hợp lệ",
}


class OpenAICompatClient:
    external = True  # sends content off the machine: subject to the rights gate

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        thinking: str = "",
        timeout: float = 300.0,
        max_attempts: int = 4,
        http: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._url = base_url.rstrip("/") + "/chat/completions"
        self.provider = urlparse(base_url).hostname or "unknown"
        self._key = api_key
        self._thinking = thinking
        self.max_attempts = max(1, max_attempts)
        self.retry_sleep = sleep
        self._http = http or httpx.Client(timeout=timeout)

    def complete(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
    ) -> LlmResult:
        body: dict[str, object] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if self._thinking:
            body["thinking"] = {"type": self._thinking}
        headers = {"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"}

        try:
            response = self._http.post(self._url, json=body, headers=headers)
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise LlmTransientError(
                type(exc).__name__, may_be_billed=not isinstance(exc, _NEVER_SENT)
            ) from None
        code = response.status_code
        if code in _REFUSED:
            raise LlmTransientError(f"HTTP {code}")
        if code >= 500:
            raise LlmTransientError(f"HTTP {code}", may_be_billed=True)
        if code != 200:
            hint = _FATAL_HINT.get(code, "lỗi từ nhà cung cấp")
            raise LlmFatalError(f"HTTP {code}: {hint}")
        try:
            data = response.json()
            choice = data["choices"][0]
            text = clean_model_text(choice["message"]["content"] or "")
            finish = str(choice.get("finish_reason") or "stop")
            usage = data.get("usage") or {}
            tokens_in = int(usage.get("prompt_tokens") or 0)
            tokens_out = int(usage.get("completion_tokens") or 0)
            cached = int(usage.get("prompt_cache_hit_tokens") or 0)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise LlmTransientError("phản hồi sai định dạng", may_be_billed=True) from None
        estimated = not (tokens_in and tokens_out)
        if not tokens_in:
            tokens_in = sum(len(m["content"]) for m in messages) // 3
        if not tokens_out:
            tokens_out = len(text) // 3
        return LlmResult(
            text,
            tokens_in,
            tokens_out,
            model,
            finish,
            estimated,
            tokens_in_cached=cached,
            model_returned=_optional(data.get("model")),
            request_id=_optional(data.get("id")),
            system_fingerprint=_optional(data.get("system_fingerprint")),
        )


def _optional(value: object) -> str | None:
    return str(value) if value else None
