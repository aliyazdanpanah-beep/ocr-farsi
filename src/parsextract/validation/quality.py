"""Quality gate: combines the individual checks into an accept / reject decision."""

from __future__ import annotations

from typing import Iterable

from parsextract.core.config import ValidationConfig
from parsextract.core.models import CheckResult, ExtractionResult, FileInfo, ValidationReport
from parsextract.validation import checks

PAGINATED_FORMATS = frozenset({"pdf", "png", "jpg", "tiff", "webp", "bmp"})


class QualityValidator:
    """Independent of any extractor. The score is an *internal heuristic*, not accuracy.

    Real accuracy (CER/WER) is measured only against ground truth in `benchmarks/`.
    """

    def __init__(self, config: ValidationConfig, languages: Iterable[str] = ("fa",)) -> None:
        self.config = config
        # Persian-specific sanity checks only run when Persian is one of the expected languages.
        self.persian_expected = any(str(lang).lower().startswith(("fa", "per")) for lang in languages)

    def validate(self, result: ExtractionResult, info: FileInfo) -> ValidationReport:
        cfg = self.config
        text = result.full_text
        expected = result.expected_pages if result.expected_pages is not None else info.page_count

        # "Empty page" logic only makes sense for paginated sources. A tiny spreadsheet tab or a
        # short text file is legitimate content, so those are judged by total size alone.
        if info.format in PAGINATED_FORMATS:
            page_check = checks.check_empty_pages(result.pages, cfg.min_page_chars, cfg.max_empty_page_ratio)
        else:
            page_check = CheckResult("empty_pages", True, 1.0, f"not applicable for '{info.format}'")
        bad_pages = checks.bad_page_numbers(result.pages, cfg.min_page_chars) if info.format in PAGINATED_FORMATS else []

        results = [
            checks.check_structure(result.pages),
            checks.check_not_empty(result.total_chars, cfg.min_chars),
            page_check,
            checks.check_expected_pages(result.pages, expected),
            checks.check_invalid_chars(text, cfg.max_invalid_char_ratio),
            checks.check_persian_ratio(text, cfg.min_persian_ratio, cfg.require_persian),
            checks.check_text_sanity(result.pages, self.persian_expected),
        ]
        failed = [c for c in results if not c.passed]
        score = sum(c.score for c in results) / len(results)
        return ValidationReport(
            passed=not failed,
            score=round(score, 3),
            checks=results,
            reasons=[f"{c.name}: {c.detail}" for c in failed],
            bad_pages=bad_pages,
        )
