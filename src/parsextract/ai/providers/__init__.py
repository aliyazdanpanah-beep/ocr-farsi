from __future__ import annotations

from typing import Callable

from parsextract.ai.providers.gemini_provider import GeminiProvider
from parsextract.ai.providers.groq_provider import GroqProvider
from parsextract.ai.providers.nemotron_provider import NemotronProvider
from parsextract.ai.providers.openai_provider import OpenAIProvider
from parsextract.core.config import Config
from parsextract.core.interfaces import AIProvider

# name -> factory(config). Pipeline code never names a provider; it only looks here.
AI_REGISTRY: dict[str, Callable[[Config], AIProvider]] = {
    "groq": lambda cfg: GroqProvider(
        cfg.api_keys.get("groq"), cfg.ai.groq_model, cfg.ai.max_retries, cfg.ai.retry_backoff_seconds
    ),
    "nemotron": lambda cfg: NemotronProvider(
        cfg.api_keys.get("nemotron"), cfg.ai.nemotron_model, cfg.ai.max_retries, cfg.ai.retry_backoff_seconds
    ),
    "openai": lambda cfg: OpenAIProvider(
        cfg.api_keys.get("openai"), cfg.ai.openai_model, cfg.ai.max_retries, cfg.ai.retry_backoff_seconds
    ),
    "gemini": lambda cfg: GeminiProvider(
        cfg.api_keys.get("gemini"), cfg.ai.gemini_model, cfg.ai.max_retries, cfg.ai.retry_backoff_seconds
    ),
}


def build_ai_providers(config: Config) -> dict[str, AIProvider]:
    return {name: AI_REGISTRY[name](config) for name in config.ai.providers if name in AI_REGISTRY}
