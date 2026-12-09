"""The `gemini` API style: Google's native generateContent request."""

from __future__ import annotations

from typing import Any

from parsextract.ai.base import PROMPT, BaseAIProvider
from parsextract.core.exceptions import ExtractionError


class GeminiProvider(BaseAIProvider):
    style = "gemini"

    @property
    def url(self) -> str:
        """`.../v1beta`, `.../v1beta/models` and a full `...:generateContent` URL are all accepted."""
        base = self.endpoint.base_url.rstrip("/")
        if base.endswith(":generateContent"):
            return base
        if not base.endswith("/models"):
            base += "/models"
        return f"{base}/{self.model.removeprefix('models/')}:generateContent"

    def _build_request(self, image_b64: str):
        # Key goes in a header, never in the URL, so it cannot leak through logged URLs.
        headers = {"x-goog-api-key": self._api_key}
        config: dict[str, Any] = {}
        if self.temperature is not None:
            config["temperature"] = self.temperature
        if self.max_tokens:
            config["maxOutputTokens"] = self.max_tokens
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": PROMPT},
                        {"inline_data": {"mime_type": "image/png", "data": image_b64}},
                    ]
                }
            ],
            "generationConfig": config,
        }
        return self.url, headers, payload

    def _parse_response(self, data: dict[str, Any]) -> str:
        candidates = data.get("candidates") if isinstance(data, dict) else None
        if not candidates:
            reason = (data.get("promptFeedback") or {}).get("blockReason", "no candidates") if isinstance(data, dict) else "bad payload"
            raise ExtractionError(f"{self.name}_empty_response", f"{self.name} returned no content ({reason})")
        candidate = candidates[0]
        parts = (candidate.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
        reason = candidate.get("finishReason")
        if reason == "MAX_TOKENS":
            raise self._truncated()
        if not text and reason not in (None, "STOP"):
            raise ExtractionError(f"{self.name}_empty_response", f"{self.name} returned no content ({reason})")
        return text
