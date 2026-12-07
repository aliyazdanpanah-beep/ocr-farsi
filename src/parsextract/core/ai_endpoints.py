"""AI endpoints declared in .env as numbered slots.

    AI_1_BASE_URL=https://api.groq.com/openai/v1
    AI_1_API_KEY=...
    AI_1_MODEL=...
    AI_1_STYLE=openai        # optional: openai (default) | gemini
    AI_1_NAME=my-label       # optional: shown in logs; default ai1

Slot numbers give the fallback order (lowest first). No company or model is known to the code:
a slot is just a URL, a key, a model name and the API style that service speaks.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Mapping

from parsextract.core.exceptions import ConfigError, SecurityError
from parsextract.core.security import is_local_host, url_host, validate_endpoint_url

AI_STYLES = ("openai", "gemini")
DEFAULT_STYLE = "openai"

_SLOT_VAR = re.compile(r"^AI_(\d+)_([A-Z_]+)$")
_SUFFIXES = {"BASE_URL": "base_url", "API_KEY": "api_key", "MODEL": "model", "STYLE": "style", "NAME": "name"}
_NAME_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$")

# Variables read by earlier versions. They are no longer used; seeing them without any AI_<n>_* slot
# means the user still has the old setup, so the error explains what to change.
LEGACY_VARIABLES = (
    "GROQ_API_KEY", "GROQ_MODEL", "OPENROUTER_API_KEY", "NEMOTRON_MODEL",
    "OPENAI_API_KEY", "OPENAI_MODEL", "GEMINI_API_KEY", "GEMINI_MODEL",
)


@dataclass
class AIEndpoint:
    slot: int
    name: str
    base_url: str = ""
    api_key: str = field(default="", repr=False)
    model: str = ""
    style: str = DEFAULT_STYLE

    def var(self, suffix: str) -> str:
        return f"AI_{self.slot}_{suffix}"

    @property
    def host(self) -> str:
        return url_host(self.base_url)

    @property
    def is_local(self) -> bool:
        return is_local_host(self.host)

    def is_complete(self) -> bool:
        """URL and model are set, and a key too unless the server is local (Ollama, vLLM, ...)."""
        return bool(self.base_url and self.model and (self.api_key or self.is_local))


def parse_ai_endpoints(env: Mapping[str, str]) -> list[AIEndpoint]:
    """Collect the AI_<n>_* variables into endpoints ordered by slot number.

    Only the shape is checked here (a misspelt variable name is an error, because it would be
    ignored silently otherwise). Whether a slot is complete and its URL safe is checked by
    `validate_ai_endpoints`, which runs when AI is enabled.
    """
    slots: dict[int, dict[str, str]] = {}
    for key, value in env.items():
        match = _SLOT_VAR.match(key)
        if match is None:
            continue
        slot, suffix = int(match.group(1)), match.group(2)
        if suffix not in _SUFFIXES:
            known = ", ".join(f"AI_{slot}_{s}" for s in _SUFFIXES)
            raise ConfigError(f"unknown variable {key} (known for this slot: {known})")
        if slot < 1:
            raise ConfigError(f"{key}: AI slot numbers start at 1")
        value = (value or "").strip()
        if value:
            slots.setdefault(slot, {})[_SUFFIXES[suffix]] = value
    endpoints = []
    for slot in sorted(slots):
        values = slots[slot]
        endpoints.append(
            AIEndpoint(
                slot=slot,
                name=values.get("name", f"ai{slot}"),
                base_url=values.get("base_url", ""),
                api_key=values.get("api_key", ""),
                model=values.get("model", ""),
                style=values.get("style", DEFAULT_STYLE).lower(),
            )
        )
    return endpoints


def legacy_ai_variables(env: Mapping[str, str]) -> list[str]:
    return [name for name in LEGACY_VARIABLES if (env.get(name) or "").strip()]


def validate_ai_endpoints(endpoints: list[AIEndpoint], legacy: list[str] = ()) -> None:
    """Fail fast, naming the exact variable, instead of skipping a broken slot silently."""
    if not endpoints and legacy:
        raise ConfigError(
            "AI providers are now configured as numbered endpoints, and "
            + ", ".join(legacy)
            + " is no longer read. Replace it with AI_1_BASE_URL, AI_1_API_KEY and AI_1_MODEL "
            "(and AI_2_* for a fallback model); see docs/ai-endpoints.md."
        )
    names: set[str] = set()
    for ep in endpoints:
        if ep.style not in AI_STYLES:
            raise ConfigError(f"{ep.var('STYLE')} must be one of {', '.join(AI_STYLES)}, got {ep.style!r}")
        if not _NAME_OK.match(ep.name):
            raise ConfigError(f"{ep.var('NAME')} may only contain letters, digits, '_', '-' and '.' (max 40 characters)")
        if ep.name in names:
            raise ConfigError(f"{ep.var('NAME')}: the name {ep.name!r} is used by more than one slot")
        names.add(ep.name)
        if ep.base_url:
            try:
                ep.base_url = validate_endpoint_url(ep.base_url)
            except SecurityError as exc:
                raise ConfigError(f"{ep.var('BASE_URL')}: {exc}") from None
        required = [("BASE_URL", ep.base_url), ("MODEL", ep.model)]
        if not ep.is_local:
            required.append(("API_KEY", ep.api_key))
        missing = [ep.var(suffix) for suffix, value in required if not value]
        if missing:
            raise ConfigError(f"AI slot {ep.slot} is incomplete: {', '.join(missing)} not set")
