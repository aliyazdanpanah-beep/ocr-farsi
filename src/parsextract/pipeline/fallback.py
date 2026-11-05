"""Fallback rules: when to keep partial results and how to merge page-level output."""

from __future__ import annotations

from typing import Optional

from parsextract.core.models import ExtractionResult, PageContent, ValidationReport

# If *only* these checks failed, earlier good pages are worth keeping and the next stage
# is asked to redo just the bad pages. Any other failure (garbled text, wrong structure)
# means the earlier output is untrustworthy and is discarded.
PAGE_LEVEL_CHECKS = {"empty_pages", "empty_output", "expected_pages"}


def keep_partial(report: ValidationReport) -> bool:
    failed = set(report.failed_checks)
    return bool(report.bad_pages) and bool(failed) and failed <= PAGE_LEVEL_CHECKS


def merge_pages(
    kept: dict[int, PageContent], new_pages: list[PageContent], min_page_chars: int
) -> dict[int, PageContent]:
    """Add `new_pages` to `kept`. An existing page is only replaced when it is bad and the new
    version has more text."""
    merged = dict(kept)
    for page in new_pages:
        old = merged.get(page.page_number)
        if old is None:
            merged[page.page_number] = page
        elif len(old.text.strip()) < min_page_chars and len(page.text.strip()) > len(old.text.strip()):
            merged[page.page_number] = page
    return merged


def build_merged_result(
    pages: dict[int, PageContent],
    last: ExtractionResult,
    methods: list[str],
    expected_pages: Optional[int],
) -> ExtractionResult:
    ordered = [pages[n] for n in sorted(pages)]
    return ExtractionResult(
        pages=ordered,
        method=last.method,
        provider=last.provider,
        expected_pages=expected_pages,
        duration_ms=last.duration_ms,
        api_calls=last.api_calls,
        meta={**last.meta, "methods_used": list(methods)},
    )
