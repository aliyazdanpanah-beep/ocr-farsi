"""The `openai` API style: chat completions with an image, as spoken by OpenAI and by most other
services (Groq, OpenRouter, Together, Mistral, DeepSeek, Ollama, vLLM, LM Studio, ...).

Servers differ in small ways, so the provider tolerates them instead of assuming one vendor:
a reply may carry the text as a string or as a list of parts, a server may reject `temperature`
(some reasoning models) or want `max_completion_tokens` instead of `max_tokens`, and some return
an error object with HTTP 200.
"""

from __future__ import annotations

from typing import Any

from parsextract.ai.base import PROMPT, BaseAIProvider
from parsextract.core.exceptions import ExtractionError
from parsextract.core.security import redact


class OpenAICompatProvider(BaseAIProvider):
    style = "openai"
    _token_param = "max_tokens"

    @property
    def url(self) -> str:
        """The base URL with or without the final path: both `.../v1` and `.../v1/chat/completions` work."""
        base = self.endpoint.base_url.rstrip("/")
        return base if base.endswith("/chat/completions") else f"{base}/chat/completions"

    def _build_request(self, image_b64: str):
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": PROMPT},
                        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_b64}"}},
                    ],
                }
            ],
        }
        if self.temperature is not None:
            payload["temperature"] = self.temperature
        if self.max_tokens:
            payload[self._token_param] = self.max_tokens
        return self.url, headers, payload

    def _adapt_after_rejection(self, payload: dict[str, Any], body: str) -> bool:
        text = body.lower()
        if "temperature" in text and "temperature" in payload:
            payload.pop("temperature")
            self.temperature = None  # later pages go without it too
            return True
        if "max_completion_tokens" in text and "max_tokens" in payload:
            payload["max_completion_tokens"] = payload.pop("max_tokens")
            self._token_param = "max_completion_tokens"
            return True
        return False

    def _parse_response(self, data: dict[str, Any]) -> str:
        if isinstance(data, dict) and data.get("error"):
            error = data["error"]
            message = error.get("message", "") if isinstance(error, dict) else str(error)
            raise ExtractionError(f"{self.name}_api_error", redact(f"{self.name}: {message}"[:200], [self._api_key]))
        try:
            choice = data["choices"][0]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            shape = f"keys: {sorted(data)[:8]}" if isinstance(data, dict) else f"type: {type(data).__name__}"
            raise ExtractionError(f"{self.name}_bad_response", f"unexpected response structure ({shape})") from exc
        if choice.get("finish_reason") == "length":
            raise self._truncated()
        if isinstance(content, list):  # a list of parts: [{"type": "text", "text": "..."}]
            content = "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)
        return content or ""
