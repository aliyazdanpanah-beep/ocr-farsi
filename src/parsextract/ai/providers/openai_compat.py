"""The `openai` API style: chat completions with an image, as spoken by OpenAI and by most other
services (Groq, OpenRouter, Together, Mistral, DeepSeek, Ollama, vLLM, LM Studio, ...)."""

from __future__ import annotations

from typing import Any

from parsextract.ai.base import PROMPT, BaseAIProvider
from parsextract.core.exceptions import ExtractionError


class OpenAICompatProvider(BaseAIProvider):
    style = "openai"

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
            payload["max_tokens"] = self.max_tokens
        return self.url, headers, payload

    def _parse_response(self, data: dict[str, Any]) -> str:
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ExtractionError(f"{self.name}_bad_response", "unexpected response structure") from exc
        return content or ""
