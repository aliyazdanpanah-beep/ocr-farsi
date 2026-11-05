from __future__ import annotations

from typing import Any

from parsextract.ai.base import PROMPT, BaseAIProvider
from parsextract.core.exceptions import ExtractionError


class GeminiProvider(BaseAIProvider):
    name = "gemini"
    base_url = "https://generativelanguage.googleapis.com/v1beta/models"

    def _build_request(self, image_b64: str):
        # Key goes in a header, never in the URL, so it cannot leak through logged URLs.
        url = f"{self.base_url}/{self.model}:generateContent"
        headers = {"x-goog-api-key": self._api_key}
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": PROMPT},
                        {"inline_data": {"mime_type": "image/png", "data": image_b64}},
                    ]
                }
            ],
            "generationConfig": {"temperature": 0},
        }
        return url, headers, payload

    def _parse_response(self, data: dict[str, Any]) -> str:
        candidates = data.get("candidates") if isinstance(data, dict) else None
        if not candidates:
            reason = (data.get("promptFeedback") or {}).get("blockReason", "no candidates") if isinstance(data, dict) else "bad payload"
            raise ExtractionError("gemini_empty_response", f"Gemini returned no content ({reason})")
        parts = (candidates[0].get("content") or {}).get("parts") or []
        return "".join(p.get("text", "") for p in parts if isinstance(p, dict))
