"""Persian word tokenisation for the lexicon: letters only, canonical letter forms."""

from __future__ import annotations

import re

ZWNJ = "\u200c"

# Persian/Arabic letters only (no digits U+0660-0669 / U+06F0-06F9, no Arabic punctuation).
_FA_LETTERS = "\u0620-\u064A\u066E-\u06D5\u06FA-\u06FF"
# A word: letters, optionally with ZWNJ between letters ("می‌شود"); never starts or ends with ZWNJ.
_WORD = re.compile(rf"[{_FA_LETTERS}](?:[{_FA_LETTERS}{ZWNJ}]*[{_FA_LETTERS}])?")
# Tatweel and short-vowel marks would otherwise split a word ("مَدرسه") or break a lookup.
_DECORATION = re.compile("[\u0640\u064B-\u065F\u0670]")
_LETTER_FORMS = str.maketrans({"\u064A": "\u06CC", "\u0649": "\u06CC", "\u0643": "\u06A9"})  # ي ى -> ی, ك -> ک

_FA_LETTER = re.compile(f"[{_FA_LETTERS}]")

MIN_LETTERS = 2  # one-letter "words" are mostly OCR noise and carry no signal


def canonical(text: str) -> str:
    """Arabic yeh/kaf -> Persian, marks and tatweel removed. Idempotent."""
    return _DECORATION.sub("", text).translate(_LETTER_FORMS)


def letter_counts(text: str) -> tuple[int, int]:
    """(Persian letters, other letters) in `text`; digits, spaces and punctuation are ignored."""
    text = canonical(text)
    persian = len(_FA_LETTER.findall(text))
    return persian, sum(1 for c in text if c.isalpha()) - persian


def tokenize(text: str) -> list[str]:
    """Persian words of `text`, in order and with repeats, in canonical form."""
    return [w for w in _WORD.findall(canonical(text)) if len(w.replace(ZWNJ, "")) >= MIN_LETTERS]
