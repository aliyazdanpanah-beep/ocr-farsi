"""Post-extraction text normalisation (spacing / Persian word boundaries)."""

from __future__ import annotations

from parsextract.core.models import ExtractionResult
from parsextract.normalize.persian import (
    ZWNJ,
    apply_rules,
    normalize_text,
    segment_glued_words,
)

# Extractors that already normalised their output before this feature existed.
# In ``off`` mode only these are normalised, so output stays identical to the old
# behaviour (OCR/AI text was passed through untouched).
_LEGACY_NORMALISED_METHODS = frozenset({"native_pdf", "docx", "xlsx", "text"})

__all__ = [
    "ZWNJ",
    "apply_rules",
    "normalize_text",
    "normalize_result",
    "segment_glued_words",
]


def normalize_result(result: ExtractionResult, mode: str) -> None:
    """Normalise every page in-place, preserving the pre-normalisation text.

    ``page.text_raw`` is set once, the first time a page is normalised, so a page
    that survives several fallback attempts keeps its original extraction text.
    """
    if mode not in {"off", "rules", "segment"}:
        raise ValueError(f"unknown spacing mode: {mode!r}")

    for page in result.pages:
        if page.text_raw is None:
            page.text_raw = page.text
        if mode == "off" and page.method not in _LEGACY_NORMALISED_METHODS:
            continue
        protect_tables = bool(page.meta.get("markdown", False))
        page.text = normalize_text(page.text, mode, protect_tables=protect_tables)
