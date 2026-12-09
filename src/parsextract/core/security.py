"""Path-safety helpers and secret redaction."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable
from urllib.parse import urlsplit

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


_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def url_host(url: str) -> str:
    """Host part of `url` (no credentials, no port); empty when it cannot be parsed."""
    try:
        return urlsplit(url).hostname or ""
    except ValueError:
        return ""


def is_local_host(host: str) -> bool:
    return host.lower() in _LOCAL_HOSTS


def validate_endpoint_url(url: str) -> str:
    """Return the stripped `url` if it is safe to send an API key and document pages to.

    The URL comes from the user's .env, so it is checked before anything is sent: only http(s),
    plain http only for a local server (Ollama, vLLM, ...), no credentials inside the URL and a
    real host. The message never repeats the URL, which could contain a secret.
    """
    url = url.strip()
    if not url:
        raise SecurityError("the URL is empty")
    if re.search(r"[\s\x00-\x1f]", url):
        raise SecurityError("the URL contains spaces or control characters")
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018 - raises ValueError for an invalid port
    except ValueError:
        raise SecurityError("the URL is not valid") from None
    if parts.scheme not in ("http", "https"):
        raise SecurityError(f"the URL scheme {parts.scheme or '(none)'!r} is not allowed; use https://")
    if parts.username is not None or parts.password is not None:
        raise SecurityError("the URL must not contain a user name or password; put the key in the API key variable")
    host = parts.hostname or ""
    if not host:
        raise SecurityError("the URL has no host")
    if parts.scheme == "http" and not is_local_host(host):
        raise SecurityError("plain http is only allowed for localhost; use https://")
    return url
