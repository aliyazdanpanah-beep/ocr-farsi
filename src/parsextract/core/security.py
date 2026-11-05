"""Path-safety helpers and secret redaction."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

from parsextract.core.exceptions import SecurityError

# Patterns of well-known credential shapes. Exact secret values are redacted too.
_SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{12,}"),  # OpenAI style
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),  # Google API key
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{8,}"),
    re.compile(r"(?i)(api[_-]?key|x-goog-api-key|authorization)\s*[=:]\s*\S+"),
]

REDACTED = "***REDACTED***"


def ensure_within(base: Path, target: Path) -> Path:
    """Resolve `target` and make sure it stays inside `base`. Returns the resolved path."""
    base_r = base.resolve()
    target_r = target.resolve()
    try:
        target_r.relative_to(base_r)
    except ValueError:
        raise SecurityError(f"path escapes its base directory: {target}") from None
    return target_r


def redact(text: str, secrets: Iterable[str] = ()) -> str:
    """Remove known secret values and credential-shaped strings from `text`."""
    if not text:
        return text
    for secret in secrets:
        if secret and len(secret) >= 4:
            text = text.replace(secret, REDACTED)
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(REDACTED, text)
    return text
