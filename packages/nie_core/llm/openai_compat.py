"""Minimal OpenAI-compatible chat client (works with DeepSeek).

Never logs or raises prompts, keys or response bodies.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from urllib.parse import urlparse

import httpx

from nie_core.llm.types import LlmFatalError, LlmResult, LlmTransientError
from nie_core.writing.text import clean_model_text

_TRANSIENT = {408, 409, 425, 429, 500, 502, 503, 504}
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
        self._max_attempts = max(1, max_attempts)
        self._http = http or httpx.Client(timeout=timeout)
        self._sleep = sleep

    def complete(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
        before_attempt: Callable[[], None] | None = None,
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

        last = "không rõ"
        for attempt in range(self._max_attempts):
            response: httpx.Response | None = None
            if before_attempt is not None:
                before_attempt()  # raises when rights were revoked or budget changed
            try:
                response = self._http.post(self._url, json=body, headers=headers)
            except httpx.HTTPError as exc:
                last = type(exc).__name__
            if response is not None:
                code = response.status_code
                if code == 200:
                    try:
                        data = response.json()
                        text = clean_model_text(data["choices"][0]["message"]["content"] or "")
                        usage = data.get("usage") or {}
                        tokens_in = int(usage.get("prompt_tokens") or 0)
                        tokens_out = int(usage.get("completion_tokens") or 0)
                    except (ValueError, KeyError, IndexError, TypeError):
                        last = "phản hồi sai định dạng"
                    else:
                        if not tokens_in:
                            tokens_in = sum(len(m["content"]) for m in messages) // 3
                        if not tokens_out:
                            tokens_out = len(text) // 3
                        return LlmResult(text, tokens_in, tokens_out, model)
                elif code in _TRANSIENT:
                    last = f"HTTP {code}"
                else:
                    hint = _FATAL_HINT.get(code, "lỗi từ nhà cung cấp")
                    raise LlmFatalError(f"HTTP {code}: {hint}")
            if attempt < self._max_attempts - 1:
                self._sleep(min(2 ** (attempt + 1), 30))
        raise LlmTransientError(f"Gọi API thất bại sau {self._max_attempts} lần ({last})")
