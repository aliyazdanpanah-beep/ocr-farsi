"""Small, pure quality checks. Each returns a CheckResult; none touches files or engines."""

from __future__ import annotations

import unicodedata
from typing import Optional, Sequence

from parsextract.core.models import CheckResult, PageContent

_PERSIAN_RANGES = (
    (0x0600, 0x06FF),
    (0x0750, 0x077F),
    (0x08A0, 0x08FF),
    (0xFB50, 0xFDFF),
    (0xFE70, 0xFEFF),
)
_ALLOWED_CONTROLS = {"\n", "\r", "\t"}


def is_persian_letter(ch: str) -> bool:
    code = ord(ch)
    return ch.isalpha() and any(lo <= code <= hi for lo, hi in _PERSIAN_RANGES)


def persian_ratio(text: str) -> Optional[float]:
    """Share of Arabic-script letters among all letters; None when there are no letters."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return None
    return sum(1 for c in letters if is_persian_letter(c)) / len(letters)


def detect_language(text: str) -> str:
    """Very coarse language label for output metadata: 'fa', 'en', 'mixed' or 'unknown'."""
    ratio = persian_ratio(text)
    if ratio is None:
        return "unknown"
    if ratio >= 0.6:
        return "fa"
    if ratio <= 0.05:
        return "en"
    return "mixed"


def invalid_char_count(text: str) -> int:
    """U+FFFD, stray control characters and private-use code points."""
    bad = 0
    for ch in text:
        if ch == "�":
            bad += 1
        elif ch in _ALLOWED_CONTROLS:
            continue
        else:
            category = unicodedata.category(ch)
            if category == "Cc" or category == "Co":
                bad += 1
    return bad


def check_not_empty(total_chars: int, min_chars: int) -> CheckResult:
    passed = total_chars >= min_chars
    score = 1.0 if passed else (total_chars / min_chars if min_chars else 0.0)
    detail = f"{total_chars} meaningful characters (minimum {min_chars})"
    return CheckResult("empty_output", passed, round(score, 3), detail)


def bad_page_numbers(pages: Sequence[PageContent], min_page_chars: int) -> list[int]:
    return [p.page_number for p in pages if len(p.text.strip()) < min_page_chars]


def check_empty_pages(
    pages: Sequence[PageContent], min_page_chars: int, max_ratio: float
) -> CheckResult:
    if not pages:
        return CheckResult("empty_pages", False, 0.0, "no pages were extracted")
    bad = bad_page_numbers(pages, min_page_chars)
    ratio = len(bad) / len(pages)
    passed = ratio <= max_ratio
    detail = f"{len(bad)} of {len(pages)} pages are empty or nearly empty (allowed ratio {max_ratio:g})"
    if bad:
        shown = ", ".join(map(str, bad[:10])) + (" ..." if len(bad) > 10 else "")
        detail += f"; pages: {shown}"
    return CheckResult("empty_pages", passed, round(1.0 - ratio, 3), detail)


def check_expected_pages(pages: Sequence[PageContent], expected: Optional[int]) -> CheckResult:
    if expected is None:
        return CheckResult("expected_pages", True, 1.0, "page count unknown; not checked")
    got = len({p.page_number for p in pages})
    passed = got >= expected
    score = 1.0 if expected == 0 else min(1.0, got / expected)
    return CheckResult("expected_pages", passed, round(score, 3), f"{got} of {expected} expected pages present")


def check_invalid_chars(text: str, max_ratio: float) -> CheckResult:
    if not text:
        return CheckResult("invalid_characters", True, 1.0, "no text")
    ratio = invalid_char_count(text) / len(text)
    passed = ratio <= max_ratio
    return CheckResult(
        "invalid_characters",
        passed,
        round(max(0.0, 1.0 - ratio), 3),
        f"{ratio:.2%} replacement/control characters (allowed {max_ratio:.2%})",
    )


def check_persian_ratio(text: str, min_ratio: float, required: bool) -> CheckResult:
    ratio = persian_ratio(text)
    if not required:
        shown = "no letters" if ratio is None else f"{ratio:.0%} Persian/Arabic-script letters"
        return CheckResult("persian_ratio", True, 1.0, f"{shown} (not enforced)")
    if ratio is None:
        return CheckResult("persian_ratio", False, 0.0, "no letters found but Persian text was required")
    passed = ratio >= min_ratio
    return CheckResult(
        "persian_ratio",
        passed,
        round(min(1.0, ratio / min_ratio) if min_ratio else 1.0, 3),
        f"{ratio:.0%} Persian letters (required at least {min_ratio:.0%})",
    )


def check_structure(pages: Sequence[PageContent]) -> CheckResult:
    numbers = [p.page_number for p in pages]
    problems = []
    if len(numbers) != len(set(numbers)):
        problems.append("duplicate page numbers")
    if numbers != sorted(numbers):
        problems.append("pages out of order")
    if any(not isinstance(p.text, str) for p in pages):
        problems.append("non-string page text")
    passed = not problems
    return CheckResult("structure", passed, 1.0 if passed else 0.0, "ok" if passed else "; ".join(problems))
