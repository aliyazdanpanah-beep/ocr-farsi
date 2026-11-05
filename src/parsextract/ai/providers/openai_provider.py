from __future__ import annotations

from typing import Any

from parsextract.ai.base import PROMPT, BaseAIProvider
from parsextract.core.exceptions import ExtractionError


class OpenAIProvider(BaseAIProvider):
    name = "openai"
    endpoint = "https://api.openai.com/v1/chat/completions"

    def _build_request(self, image_b64: str):
        headers = {"Authorization": f"Bearer {self._api_key}"}
        payload = {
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
        return self.endpoint, headers, payload

    def _parse_response(self, data: dict[str, Any]) -> str:
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ExtractionError("openai_bad_response", "unexpected response structure") from exc
        return content or ""
