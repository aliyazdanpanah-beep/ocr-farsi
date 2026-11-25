"""Deterministic Persian spacing normalisation.

This module has no network or AI dependency. It provides two layers:

* :func:`apply_rules` — character mapping, tatweel removal, whitespace / punctuation
  cleanup and conservative ZWNJ (half-space) rules.
* :func:`segment_glued_words` — opt-in min-cost segmentation of unusually long,
  letter-only Persian tokens using :data:`wordlist_fa.WORDS`.

Everything is idempotent: ``f(f(x)) == f(x)``. Protected regions (code blocks,
URLs, e-mail addresses, Markdown table lines and Latin runs) are never modified.
"""

from __future__ import annotations

import math
import re
from typing import Iterable, Optional

from parsextract.normalize.wordlist_fa import WORDS

ZWNJ = "\u200C"
TATWEEL = "\u0640"

# Invisible bidi marks (LRM / RLM) that extractors sometimes leave between words.
_BIDI_MARKS: dict[int, None] = {0x200E: None, 0x200F: None}

_ARABIC_TO_PERSIAN = {
    "\u064A": "\u06CC",  # ي → ی
    "\u0643": "\u06A9",  # ك → ک
}

# Persian/Arabic *letters* only. The block U+0600-06FF also holds digits (U+0660-0669,
# U+06F0-06F9) and Arabic punctuation (U+060C, U+061B, U+061F), which must not be treated as
# letters: "۳.۵" and "۱۲:۳۰" are numbers, not two words joined by punctuation.
_FA_LETTERS = "\u0620-\u064A\u066E-\u06D5\u06FA-\u06FF"
_FA_DIGITS = "0-9\u0660-\u0669\u06F0-\u06F9"

# A Persian token candidate for segmentation: letters only, no ZWNJ/digits/Latin.
_GLUED_TOKEN = re.compile(r"(?<![\w\u200c])[\u0600-\u06FF]{10,}(?![\w\u200c])")
_PERSIAN_LETTER = re.compile(r"[\u0600-\u06FF]")

# Regions the normaliser must not touch. Order matters: fenced code first.
_PROTECTED = re.compile(
    r"```.*?```"          # fenced code block (```)
    r"|~~~.*?~~~"         # fenced code block (~~~)
    r"|`[^`\n]*`"          # inline code
    r"|https?://[^\s<>()]+"  # URL
    r"|www\.[^\s<>()]+"     # URL without scheme
    r"|[\w.+-]+@[\w-]+(?:\.[\w-]+)+"  # e-mail
    r"|[A-Za-z][A-Za-z0-9_@./:+#-]*",  # Latin word / identifier
    re.DOTALL,
)

_SPACE_RUN = re.compile(r"[ \t]{2,}")

# Verb prefixes: می / نمی followed by a Persian verb.
_VERB_PREFIX = re.compile(rf"(?<![{_FA_LETTERS}])(نمی|می)[ \t]+(?=[{_FA_LETTERS}])")

# Suffixes that attach to the preceding word with a ZWNJ.
_SUFFIX = re.compile(rf"([{_FA_LETTERS}]{{2,}})[ \t]+(ترین|های|ها|تر|مان|تان|شان)(?![{_FA_LETTERS}])")

_COMPARATIVE = {"تر", "ترین"}
_PREPOSITIONS = {
    "به", "از", "با", "در", "بر", "که", "را", "و", "تا", "یا", "این", "آن",
    "هر", "چه", "هم", "نه", "بی", "می", "نمی",
}
_POSSESSIVE = {"مان", "تان", "شان"}

_PERSIAN_PUNCT_NO_SPACE_BEFORE = re.compile(r"[ \t]+([،؛:؟!])")
# A space is added after ، ؛ ؟ ! unless what follows is whitespace, more punctuation ("!!!", "؟؟؟",
# "؟!"), a closing bracket/quote, or (for "،") the next digit of a number such as "۱،۲۳۴".
_PERSIAN_PUNCT_SPACE_AFTER = re.compile(r"([،؛؟!])(?=[^\s،؛؟!:.…)\]}»\"'”’])")
_PERIOD_SPACE_BEFORE = re.compile(rf"(?<=[{_FA_LETTERS}])[ \t]+\.(?![0-9])")
_PERIOD_SPACE_AFTER = re.compile(rf"(?<=[{_FA_LETTERS}])\.(?=[{_FA_LETTERS}])")
_COLON_SPACE_BEFORE = re.compile(rf"(?<=[{_FA_LETTERS}])[ \t]+:")
_COLON_SPACE_AFTER = re.compile(rf"(?<=[{_FA_LETTERS}]):(?=[{_FA_LETTERS}])")


def _protected_spans(text: str, protect_tables: bool = True) -> list[tuple[int, int]]:
    spans = [m.span() for m in _PROTECTED.finditer(text) if m.end() > m.start()]
    # Markdown table lines are protected as a whole so '|' and cells are not re-flowed.
    # Extractors for XLSX/DOCX disable this because their text uses " | " as a row
    # separator and still needs normalisation inside the cells.
    if protect_tables:
        offset = 0
        for line in text.splitlines(keepends=True):
            if "|" in line:
                spans.append((offset, offset + len(line)))
            offset += len(line)
    if not spans:
        return []
    spans.sort()
    merged = [spans[0]]
    for start, end in spans[1:]:
        last_start, last_end = merged[-1]
        if start <= last_end:
            merged[-1] = (last_start, max(last_end, end))
        else:
            merged.append((start, end))
    return merged


def _map_letters(text: str) -> str:
    import unicodedata

    text = unicodedata.normalize("NFKC", text)
    text = text.translate(_BIDI_MARKS)
    text = "".join(_ARABIC_TO_PERSIAN.get(ch, ch) for ch in text)
    return text.replace(TATWEEL, "")


def _has_persian(text: str) -> bool:
    return _PERSIAN_LETTER.search(text) is not None


_DIGIT_CHARS = frozenset("0123456789\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669"
                         "\u06F0\u06F1\u06F2\u06F3\u06F4\u06F5\u06F6\u06F7\u06F8\u06F9")


def _space_after_punctuation(match: re.Match[str]) -> str:
    """Insert the space after Persian punctuation, except inside a digit group ("۱،۲۳۴")."""
    mark = match.group(1)
    text, start, end = match.string, match.start(), match.end()
    if mark == "،" and start > 0 and text[start - 1] in _DIGIT_CHARS and end < len(text) and text[end] in _DIGIT_CHARS:
        return mark
    return mark + " "


def _normalize_punctuation(text: str) -> str:
    text = _SPACE_RUN.sub(" ", text)
    text = _PERSIAN_PUNCT_NO_SPACE_BEFORE.sub(r"\1", text)
    text = _PERIOD_SPACE_BEFORE.sub(".", text)
    text = _COLON_SPACE_BEFORE.sub(":", text)
    text = _PERSIAN_PUNCT_SPACE_AFTER.sub(_space_after_punctuation, text)
    text = _PERIOD_SPACE_AFTER.sub(". ", text)
    text = _COLON_SPACE_AFTER.sub(": ", text)
    return text


def _normalize_half_spaces(text: str) -> str:
    text = _VERB_PREFIX.sub(lambda m: m.group(1) + ZWNJ, text)

    def attach(match: re.Match[str]) -> str:
        word, suffix = match.group(1), match.group(2)
        if suffix in _COMPARATIVE and word in _PREPOSITIONS:
            return match.group(0)
        if suffix in _POSSESSIVE and word in _PREPOSITIONS:
            return match.group(0)
        return word + ZWNJ + suffix

    return _SUFFIX.sub(attach, text)


def _apply_to_chunk(chunk: str) -> str:
    if not _has_persian(chunk):
        return chunk
    return _normalize_half_spaces(_normalize_punctuation(chunk))


def _map_protected(text: str, transform, protect_tables: bool = True) -> str:
    spans = _protected_spans(text, protect_tables)
    if not spans:
        return transform(text)
    parts: list[str] = []
    cursor = 0
    for start, end in spans:
        parts.append(transform(text[cursor:start]))
        parts.append(text[start:end])
        cursor = end
    parts.append(transform(text[cursor:]))
    return "".join(parts)


def apply_rules(
    text: str, *, letter_mapping: bool = True, protect_tables: bool = True
) -> str:
    """Apply the default (``rules`` mode) normalisation to *text*.

    ``letter_mapping=False`` disables every rule that changes a non-whitespace
    character, which makes the spacing-only guarantee directly testable.
    """
    if not text:
        return text

    if letter_mapping:
        text = _map_protected(text, _map_letters, protect_tables)

    return _map_protected(text, _apply_to_chunk, protect_tables)


def _segment_token(token: str, words: frozenset[str]) -> str:
    """Min-cost (fewest pieces) segmentation; return *token* if none is complete."""
    if token in words:
        return token
    if not words:
        return token
    max_len = max(len(w) for w in words)
    length = len(token)
    best: list[float] = [math.inf] * (length + 1)
    back: list[Optional[int]] = [None] * (length + 1)
    best[0] = 0.0
    for end in range(1, length + 1):
        for start in range(max(0, end - max_len), end):
            if best[start] == math.inf:
                continue
            piece = token[start:end]
            if piece not in words:
                continue
            cost = best[start] + 1.0
            if cost < best[end]:
                best[end] = cost
                back[end] = start
    if best[length] == math.inf:
        return token
    pieces: list[str] = []
    end = length
    while end > 0:
        start = back[end]
        assert start is not None
        pieces.append(token[start:end])
        end = start
    pieces.reverse()
    return " ".join(pieces)


def segment_glued_words(
    text: str,
    words: Optional[Iterable[str]] = None,
    *,
    protect_tables: bool = True,
) -> str:
    """Segment unusually long letter-only Persian tokens.

    Tokens containing digits, Latin letters, ZWNJ or URL/code context are skipped.
    The default dictionary is :data:`wordlist_fa.WORDS`.
    """
    if not text:
        return text
    vocabulary = frozenset(words) if words is not None else WORDS
    protected = _protected_spans(text, protect_tables)

    def replace(match: re.Match[str]) -> str:
        start, end = match.span()
        if any(p_start < end and start < p_end for p_start, p_end in protected):
            return match.group(0)
        return _segment_token(match.group(0), vocabulary)

    return _GLUED_TOKEN.sub(replace, text)


def normalize_text(text: str, mode: str, *, protect_tables: bool = True) -> str:
    """Dispatch on the configured ``normalize.spacing`` mode."""
    if mode == "off":
        from parsextract.core.persian_normalizer import normalize_persian

        return normalize_persian(text)
    if mode == "rules":
        return apply_rules(text, protect_tables=protect_tables)
    if mode == "segment":
        rules = apply_rules(text, protect_tables=protect_tables)
        return segment_glued_words(rules, protect_tables=protect_tables)
    raise ValueError(f"unknown spacing mode: {mode!r}")
