from __future__ import annotations

from parsextract.ai.base import BaseAIProvider
from parsextract.ai.providers.gemini_provider import GeminiProvider
from parsextract.ai.providers.openai_compat import OpenAICompatProvider
from parsextract.core.config import Config
from parsextract.core.interfaces import AIProvider

# api style -> provider class. The pipeline never names a company or a model; it only gets the
# endpoints the user declared in .env (AI_<n>_*) and the class that speaks each one's API style.
STYLE_REGISTRY: dict[str, type[BaseAIProvider]] = {
    "openai": OpenAICompatProvider,
    "gemini": GeminiProvider,
}


def build_ai_providers(config: Config) -> dict[str, AIProvider]:
    """One provider per configured endpoint, in slot order (= fallback order), keyed by its name."""
    return {
        ep.name: STYLE_REGISTRY[ep.style](
            ep, config.ai.max_retries, config.ai.retry_backoff_seconds, config.ai.temperature, config.ai.max_tokens
        )
        for ep in config.ai_endpoints
        if ep.style in STYLE_REGISTRY
    }
