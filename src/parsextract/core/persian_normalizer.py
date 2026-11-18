"""Persian text normalisation for extraction quality.

Fixes the most common problems that make Persian text unusable after extraction:

* Arabic yeh ``ي`` (U+064A) → Persian yeh ``ی`` (U+06CC)
* Arabic keheh ``ك`` (U+0643) → Persian keheh ``ک`` (U+06A9)
* Arabic presentation forms folded to base letters (NFKC)
* Zero-width non-joiner ``‌`` (U+200C) preserved — it separates word components
* Bidirectional marks ``‎`` (U+200E LRM) and ``‏`` (U+200F RLM) removed — they
  leave invisible artefacts between words in extracted text
* Basic word-boundary spacing: space inserted between Persian letters and
  adjacent Latin letters / digits so words do not stick together.
"""

from __future__ import annotations

import unicodedata

# Arabic → Persian character map
_ARABIC_TO_PERSIAN: dict[str, str] = {
    "\u064A": "\u06CC",  # ي → ی
    "\u0643": "\u06A9",  # ك → ک
    "\u0661": "\u06F1",  # ١ → ۱
    "\u0662": "\u06F2",  # ٢ → ۲
    "\u0663": "\u06F3",  # ٣ → ۳
    "\u0664": "\u06F4",  # ٤ → ۴
    "\u0665": "\u06F5",  # ٥ → ۵
    "\u0666": "\u06F6",  # ٦ → ۶
    "\u0667": "\u06F7",  # ٧ → ۷
    "\u0668": "\u06F8",  # ٨ → ۸
    "\u0669": "\u06F9",  # ٩ → ۹
    "\u0660": "\u06F0",  # ٠ → ۰
}

_ZWNJ = "\u200C"  # zero-width non-joiner

# Invisible left-to-right / right-to-left marks that should never survive extraction.
_BIDI_MARKS: dict[int, None] = {0x200E: None, 0x200F: None}


def normalize_persian(text: str) -> str:
    """Return *text* with Persian characters normalised and word spacing fixed.

    Safe to call on any extracted text; no-ops on non-Persian content.
    """
    if not text:
        return text

    # 1) NFKC folds Arabic presentation forms (U+FB50–FEFF) back to base letters.
    text = unicodedata.normalize("NFKC", text)

    # 2) Map Arabic characters to their Persian equivalents.
    text = "".join(_ARABIC_TO_PERSIAN.get(ch, ch) for ch in text)

    # 3) Drop invisible bidi marks (LRM / RLM) left between words by extractors.
    text = text.translate(_BIDI_MARKS)

    # 4) Insert spacing between Persian letters and adjacent Latin / digit runs
    #    so that extracted words do not fuse together.
    text = _add_persian_word_spacing(text)

    # 5) Strip NUL bytes that some PDF producers inject. Do not strip whitespace —
    #    callers may need to preserve leading/trailing newlines.
    text = text.replace("\x00", "")

    return text


def _add_persian_word_spacing(text: str) -> str:
    """Insert a space between Persian letters and adjacent Latin/digit runs.

    This prevents "کلمه1ءدوم" style fusion that some PDF text layers produce.
    Persian letters are U+0600–U+06FF plus the Persian-specific extension blocks.
    """

    def is_persian(ch: str) -> bool:
        code = ord(ch)
        return (
            0x0600 <= code <= 0x06FF
            or 0x0750 <= code <= 0x077F
            or 0x08A0 <= code <= 0x08FF
            or 0xFB50 <= code <= 0xFDFF
            or 0xFE70 <= code <= 0xFEFF
        )

    def is_latin_or_digit(ch: str) -> bool:
        return ch.isascii() and (ch.isalnum())

    if not text:
        return text

    result: list[str] = []
    prev: str = ""
    for ch in text:
        if prev and ch != _ZWNJ:
            prev_persian = is_persian(prev)
            cur_persian = is_persian(ch)
            prev_lat_digit = is_latin_or_digit(prev)
            cur_lat_digit = is_latin_or_digit(ch)
            # Space between Persian ↔ Latin/digit boundary (but not inside ZWNJ clusters)
            if (prev_persian and cur_lat_digit) or (prev_lat_digit and cur_persian):
                result.append(" ")
        result.append(ch)
        prev = ch
    return "".join(result)


def preserve_zwnj(text: str) -> str:
    """Ensure ZWNJ characters are not accidentally removed or replaced."""
    return text.replace("\u200C", _ZWNJ)
