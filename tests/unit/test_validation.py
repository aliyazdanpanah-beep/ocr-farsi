from pathlib import Path

import pytest

from helpers import EN_SENTENCE, FA_LONG
from parsextract.core.config import ValidationConfig
from parsextract.core.models import ExtractionResult, FileInfo, PageContent
from parsextract.validation import checks
from parsextract.validation.quality import QualityValidator


def info(fmt="pdf", pages=None) -> FileInfo:
    return FileInfo(Path("x"), "x", fmt, 1, "0" * 64, page_count=pages)


def result(*texts: str, expected=None) -> ExtractionResult:
    return ExtractionResult(
        pages=[PageContent(i, t) for i, t in enumerate(texts, start=1)],
        method="m", provider="p", expected_pages=expected,
    )


def validate(res, fmt="pdf", **cfg):
    return QualityValidator(ValidationConfig(**cfg)).validate(res, info(fmt))


class TestChecks:
    def test_persian_ratio(self):
        assert checks.persian_ratio("سلام") == 1.0
        assert checks.persian_ratio("abc") == 0.0
        assert checks.persian_ratio("123 !!") is None
        assert 0.4 < checks.persian_ratio("سلام abcd") < 0.6

    @pytest.mark.parametrize("text,lang", [(FA_LONG, "fa"), (EN_SENTENCE, "en"), ("سلام hello world", "mixed"), ("123", "unknown")])
    def test_detect_language(self, text, lang):
        assert checks.detect_language(text) == lang

    def test_invalid_chars(self):
        assert checks.invalid_char_count("ok\n\ttext") == 0
        assert checks.invalid_char_count("a�b\x07c") == 3

    def test_invalid_char_ratio_threshold(self):
        assert checks.check_invalid_chars("a" * 100, 0.02).passed
        assert not checks.check_invalid_chars("a" * 90 + "�" * 10, 0.02).passed

    def test_empty_pages_ratio(self):
        pages = [PageContent(1, "long enough text"), PageContent(2, ""), PageContent(3, "more text here")]
        assert checks.check_empty_pages(pages, 5, 0.5).passed
        res = checks.check_empty_pages(pages, 5, 0.2)
        assert not res.passed and "2" in res.detail

    def test_structure(self):
        assert checks.check_structure([PageContent(1, "a"), PageContent(2, "b")]).passed
        assert not checks.check_structure([PageContent(1, "a"), PageContent(1, "b")]).passed
        assert not checks.check_structure([PageContent(2, "a"), PageContent(1, "b")]).passed

    def test_expected_pages(self):
        pages = [PageContent(1, "a")]
        assert checks.check_expected_pages(pages, None).passed
        assert checks.check_expected_pages(pages, 1).passed
        assert not checks.check_expected_pages(pages, 3).passed


class TestQualityValidator:
    def test_good_persian_text_passes(self):
        report = validate(result(FA_LONG), fmt="txt")
        assert report.passed and report.reasons == [] and report.score > 0.9

    def test_empty_output_rejected(self):
        report = validate(result(""), fmt="txt")
        assert not report.passed and "empty_output" in report.failed_checks

    def test_whitespace_only_is_empty(self):
        assert not validate(result("   \n\t  "), fmt="txt").passed

    def test_non_empty_but_garbage_is_rejected(self):
        report = validate(result("�" * 50 + "ab"), fmt="txt")
        assert not report.passed and "invalid_characters" in report.failed_checks

    def test_missing_pages_rejected(self):
        report = validate(result(FA_LONG, expected=3))
        assert not report.passed and "expected_pages" in report.failed_checks

    def test_blank_pages_listed_for_fallback(self):
        report = validate(result(FA_LONG, "", FA_LONG, ""))
        assert not report.passed and report.bad_pages == [2, 4]

    def test_small_sheet_is_not_an_empty_page_for_non_paginated_formats(self):
        report = validate(result("a | b | c | d | e | f | g", "x"), fmt="xlsx", min_chars=5)
        assert report.passed and report.bad_pages == []

    def test_require_persian(self):
        english = result(EN_SENTENCE * 3)
        assert validate(english, fmt="txt").passed
        report = validate(english, fmt="txt", require_persian=True)
        assert not report.passed and "persian_ratio" in report.failed_checks
        assert validate(result(FA_LONG), fmt="txt", require_persian=True).passed

    def test_threshold_is_configurable(self):
        assert not validate(result("short text"), fmt="txt", min_chars=50).passed
        assert validate(result("short text"), fmt="txt", min_chars=5).passed

    def test_score_is_bounded(self):
        for res in (result(""), result(FA_LONG)):
            assert 0.0 <= validate(res, fmt="txt").score <= 1.0
