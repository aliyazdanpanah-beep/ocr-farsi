"""Guard for the built-in Persian word list (`parsextract/normalize/wordlist_fa.py`).

Anyone can add words to that file, so these tests catch the mistakes that are easy to make and
hard to see in review. The list feeds three things:

* `--spacing segment`            splitting glued words,
* the `text_sanity` check         telling healthy Persian from reversed Persian (validation/checks.py),
* the lexicon seed                the vocabulary every project starts with.

A failing message says what is wrong and how to fix it. فارسی: پیام هر خطا می‌گوید مشکل چیست.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from parsextract.normalize import wordlist_fa
from parsextract.normalize.wordlist_fa import WORDS
from parsextract.validation.checks import garbled_reason

ZWNJ = "‌"

# Standard Persian letters. Arabic ي ك ى and Arabic-only letters (ة أ إ) are intentionally absent:
# extractors canonicalise them to ی ک, so a word spelled with them would never match.
PERSIAN_LETTERS = frozenset("ءآابپتثجچحخدذرزژسشصضطظعغفقکگلمنوهیئؤ")

# Raise this when the list grows; never lower it. It only exists to catch an accidental truncation.
MIN_WORDS = 600

# Two-letter words are allowed only when listed here. Short words are the ones that cut longer
# words in the wrong place in `segment` mode, so a new one needs a conscious decision in review:
# add it to this set in your PR and say why in the description. One-letter words are never allowed.
ALLOWED_TWO_LETTER = frozenset(
    "آب آن او ای با بد بر به تن تو جز حق حل خط در دل دم دو رو زن سر سه شب شد صد لا لب من می نا نه نو "
    "هم پا پل چپ کد کل کم گل یا یک".split()
)

# Pairs of real words that are each other's reverse (نام / مان). The reversed-text detector counts a
# word as "reversed" when its mirror image is in the list, so such a pair blurs that signal. A new pair
# is rare; if yours is a genuine, common word, add the pair here and mention it in the PR.
ALLOWED_MIRROR_PAIRS = frozenset(
    {frozenset({"مان", "نام"}), frozenset({"مدرک", "کردم"}), frozenset({"نامه", "همان"})}
)


def _source_tokens() -> list[str]:
    """The words exactly as written in the file, duplicates included (a frozenset hides them)."""
    source = Path(wordlist_fa.__file__).read_text(encoding="utf-8")
    block = re.search(r'frozenset\(\s*"""(.*?)"""\.split\(\)', source, re.S)
    assert block, "wordlist_fa.py must keep the `frozenset(\"\"\" ... \"\"\".split())` layout"
    return block.group(1).split()


def _show(words, limit: int = 15) -> str:
    items = sorted(words)
    more = f" … (+{len(items) - limit} more)" if len(items) > limit else ""
    return "، ".join(items[:limit]) + more


def test_list_is_a_nonempty_frozenset_with_a_source_note():
    assert isinstance(WORDS, frozenset)
    assert len(WORDS) >= MIN_WORDS, f"only {len(WORDS)} words; the list must not shrink below {MIN_WORDS}"
    assert isinstance(wordlist_fa.WORDS_SOURCE, str) and wordlist_fa.WORDS_SOURCE.strip()


def test_no_duplicate_words():
    duplicates = [word for word, count in Counter(_source_tokens()).items() if count > 1]
    assert not duplicates, f"listed more than once, keep a single copy: {_show(duplicates)}"


def test_only_standard_persian_letters_and_zwnj():
    bad = {}
    for word in WORDS:
        stray = sorted({ch for ch in word if ch not in PERSIAN_LETTERS and ch != ZWNJ})
        if stray:
            bad[word] = " ".join(f"U+{ord(ch):04X}" for ch in stray)
    assert not bad, (
        "words contain characters other than Persian letters and ZWNJ (digits, Latin letters, punctuation, "
        "Arabic ي ك ى, vowel marks, tatweel). Fix these: "
        + "; ".join(f"{w} [{codes}]" for w, codes in sorted(bad.items())[:10])
    )


def test_zwnj_only_between_letters():
    bad = [w for w in WORDS if w.startswith(ZWNJ) or w.endswith(ZWNJ) or ZWNJ * 2 in w]
    assert not bad, f"ZWNJ (نیم‌فاصله) must sit between two letters, never at an edge or doubled: {_show(bad)}"


def test_no_one_letter_words():
    bad = [w for w in WORDS if len(w.replace(ZWNJ, "")) < 2]
    assert not bad, f"one-letter words are never allowed: {_show(bad)}"


def test_new_two_letter_words_need_an_explicit_decision():
    two = {w for w in WORDS if len(w) == 2}
    new = two - ALLOWED_TWO_LETTER
    assert not new, (
        f"new two-letter word(s): {_show(new)}. Short words can split longer words wrongly in `segment` mode. "
        "If you are sure, add them to ALLOWED_TWO_LETTER in tests/unit/test_wordlist_fa.py and explain in the PR."
    )
    gone = ALLOWED_TWO_LETTER - two
    assert not gone, f"ALLOWED_TWO_LETTER lists words that are no longer in the list, remove them: {_show(gone)}"


def test_no_new_mirror_pairs():
    pairs = {
        frozenset({w, w[::-1]})
        for w in WORDS
        if len(w) >= 3 and w != w[::-1] and w[::-1] in WORDS
    }
    new = pairs - ALLOWED_MIRROR_PAIRS
    assert not new, (
        "these words are each other's mirror image, which weakens reversed-text detection: "
        + "; ".join(" / ".join(sorted(p)) for p in sorted(new, key=sorted))
        + ". If both are common real words, add the pair to ALLOWED_MIRROR_PAIRS and say so in the PR."
    )
    gone = ALLOWED_MIRROR_PAIRS - pairs
    assert not gone, "ALLOWED_MIRROR_PAIRS lists pairs that no longer exist, remove them"


def _chunks(words: list[str], size: int = 12):
    for start in range(0, len(words) - size + 1, size):
        yield words[start:start + size]


def test_text_sanity_accepts_the_list_and_flags_its_mirror_image():
    """End to end with the real check: text made of list words is healthy, the same words reversed are not."""
    mirror_words = {w for pair in ALLOWED_MIRROR_PAIRS for w in pair}
    usable = sorted(w for w in WORDS if len(w) >= 3 and w != w[::-1] and w not in mirror_words)
    chunks = list(_chunks(usable))
    assert chunks, "not enough words to build test sentences"
    for chunk in chunks:
        assert garbled_reason(" ".join(chunk)) is None, f"healthy text flagged: {_show(chunk)}"
        reversed_text = " ".join(w[::-1] for w in chunk)
        assert garbled_reason(reversed_text) == "reversed Persian words", (
            f"reversed text not detected for: {_show(chunk)}"
        )
