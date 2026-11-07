from __future__ import annotations

from typing import Any, Optional

from parsextract.ai.base import PROMPT, BaseAIProvider
from parsextract.core.exceptions import ExtractionError


class NemotronProvider(BaseAIProvider):
    """Nemotron via OpenRouter — OpenAI-compatible chat completions.

    Endpoint: https://openrouter.ai/api/v1/chat/completions
    Auth:     Authorization: Bearer <OPENROUTER_API_KEY>
    Model:    nvidia/nemotron-3.5-lightning:free (default)
    """

    name = "nemotron"
    endpoint = "https://openrouter.ai/api/v1/chat/completions"

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = "nvidia/nemotron-3.5-super-vl:free",
        max_retries: int = 2,
        backoff: float = 1.0,
    ) -> None:
        self._api_key = api_key or ""
        self.model = model
        self.max_retries = max_retries
        self.backoff = backoff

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
            raise ExtractionError("nemotron_bad_response", "unexpected response structure") from exc
        return content or ""
