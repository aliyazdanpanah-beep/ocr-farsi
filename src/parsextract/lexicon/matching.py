"""Is a word covered by the dictionary? Exact match plus a light, deterministic affix rule.

Persian attaches plural, possessive, comparative and verbal affixes to a stem ("کتاب‌ها",
"کتابم", "می‌روم"), so exact matching alone would report many correct words as unknown. A word
therefore also counts as known when removing ONE common suffix (and an optional verbal prefix)
leaves a stem of at least three letters that is in the dictionary.

This only ever widens "known" for words built from a known stem. It does not repair words and
it is not a stemmer: a made-up word plus "ها" on a known stem is accepted, which is why the
result is reported as lexical coverage and not as accuracy.
"""

from __future__ import annotations

from typing import Container

from parsextract.lexicon.tokens import ZWNJ

# Order does not matter: any single suffix that leaves a known stem is enough.
_SUFFIXES = (
    "هایی", "های", "ترین", "ایم", "اید", "اند", "مان", "تان", "شان",
    "ها", "تر", "ام", "ات", "اش", "ان", "ای",
    "ی", "م", "ت", "ش",  # "کتابی", "کتابم", "کتابت", "کتابش"
)
_PREFIXES = ("نمی", "می")
_MIN_STEM = 3

# Standalone affix pieces that appear after a ZWNJ ("کتاب‌ها", "می‌روم").
_AFFIXES = frozenset(_SUFFIXES) | frozenset(_PREFIXES)


def _stem_known(word: str, known: Container[str]) -> bool:
    if len(word) < _MIN_STEM:
        return False
    candidates = [word]
    for prefix in _PREFIXES:
        if word.startswith(prefix):
            candidates.append(word[len(prefix):])
    for candidate in candidates:
        if len(candidate) >= _MIN_STEM and candidate in known:
            return True
        for suffix in _SUFFIXES:
            if candidate.endswith(suffix):
                stem = candidate[: -len(suffix)]
                if len(stem) >= _MIN_STEM and stem in known:
                    return True
    return False


def _part_known(part: str, known: Container[str]) -> bool:
    return part in known or part in _AFFIXES or _stem_known(part, known)


def is_known(word: str, known: Container[str]) -> bool:
    """`word` is a canonical token from `tokenize`; `known` holds canonical dictionary words."""
    if word in known:
        return True
    if ZWNJ in word:
        if word.replace(ZWNJ, "") in known:
            return True
        parts = word.split(ZWNJ)
        # every part must be a word or an affix, and at least one must be a real word
        return all(_part_known(p, known) for p in parts) and any(p in known or _stem_known(p, known) for p in parts)
    return _stem_known(word, known)
