"""`text_sanity`: extraction output that is non-empty but is mojibake or reversed Persian.

Such text used to pass every check when `require_persian = false`, so it was accepted and the
OCR/AI stages never ran for PDFs with a broken font encoding.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import FakeOCR
from helpers import EN_SENTENCE, FA_LONG, FA_SENTENCE, make_text_pdf
from parsextract.core.config import ValidationConfig
from parsextract.core.models import AttemptStatus, DocState, ExtractionResult, FileInfo, PageContent
from parsextract.validation import checks
from parsextract.validation.quality import QualityValidator

# Persian text decoded with the wrong code page: what a PDF with a broken ToUnicode map yields.
MOJIBAKE = FA_LONG.encode("cp1256", errors="ignore").decode("cp1252", errors="ignore")
REVERSED = " ".join(word[::-1] for word in FA_LONG.split())
FRENCH = "Élève à l'école, où l'été dernier nous avons étudié la géométrie et l'histoire. " * 3


def pages(*texts: str) -> list[PageContent]:
    return [PageContent(i, t) for i, t in enumerate(texts, start=1)]


def validate(text_pages, fmt="txt", languages=("fa",)):
    result = ExtractionResult(pages=text_pages, method="m", provider="p")
    info = FileInfo(Path("x"), "x", fmt, 1, "0" * 64)
    return QualityValidator(ValidationConfig(), languages).validate(result, info)


class TestGarbledReason:
    def test_mojibake_is_detected(self):
        assert MOJIBAKE and "mojibake" in checks.garbled_reason(MOJIBAKE)

    def test_reversed_persian_is_detected(self):
        assert "reversed" in checks.garbled_reason(REVERSED)

    def test_unmapped_glyphs_are_detected(self):
        assert "cid" in checks.garbled_reason("(cid:12)(cid:40)(cid:7)(cid:9)(cid:15) " + "abc " * 10)

    @pytest.mark.parametrize("text", [FA_LONG, FA_SENTENCE, EN_SENTENCE * 3, FRENCH])
    def test_genuine_text_is_not_flagged(self, text):
        assert checks.garbled_reason(text) is None

    def test_short_text_gives_no_evidence(self):
        assert checks.garbled_reason(MOJIBAKE[:10]) is None
        assert checks.garbled_reason("مالس ناریا") is None


class TestCheckTextSanity:
    def test_not_applied_when_persian_is_not_expected(self):
        assert checks.check_text_sanity(pages(MOJIBAKE), persian_expected=False).passed

    def test_mojibake_document_fails(self):
        res = checks.check_text_sanity(pages(MOJIBAKE), persian_expected=True)
        assert not res.passed and "mojibake" in res.detail and "page(s) 1" in res.detail

    def test_a_small_garbled_share_is_tolerated(self):
        doc = pages(*([FA_LONG] * 9), MOJIBAKE)  # about 10% garbled
        assert checks.check_text_sanity(doc, persian_expected=True).passed

    def test_a_large_garbled_share_fails(self):
        doc = pages(FA_LONG, MOJIBAKE, REVERSED)
        res = checks.check_text_sanity(doc, persian_expected=True)
        assert not res.passed and res.score < 0.5

    def test_no_text_gives_no_verdict(self):
        assert checks.check_text_sanity(pages("", "12"), persian_expected=True).passed


class TestValidatorIntegration:
    def test_mojibake_is_rejected_by_default_config(self):
        report = validate(pages(MOJIBAKE))
        assert not report.passed and "text_sanity" in report.failed_checks

    def test_reversed_persian_is_rejected_by_default_config(self):
        assert "text_sanity" in validate(pages(REVERSED)).failed_checks

    def test_good_persian_still_passes(self):
        assert validate(pages(FA_LONG)).passed

    def test_english_document_is_not_affected(self):
        assert validate(pages(EN_SENTENCE * 3)).passed
        assert validate(pages(FRENCH)).passed

    def test_english_only_configuration_skips_the_check(self):
        assert validate(pages(MOJIBAKE), languages=("en",)).passed

    def test_language_tags_with_region_count_as_persian(self):
        assert not validate(pages(MOJIBAKE), languages=("fa-IR",)).passed


def test_pdf_with_garbled_text_layer_falls_back_to_ocr(project, config, info_for):
    """The motivating case: native extraction 'succeeds' with mojibake, OCR must still run."""
    from test_orchestrator import build  # same fake-engine wiring as the other fallback tests

    ocr = FakeOCR(FA_LONG)
    orch, _ = build(config, ocr=ocr)
    pdf = make_text_pdf(project / "data" / "broken-font.pdf", [MOJIBAKE])
    result = orch.process_document(info_for(pdf))
    assert result.status == DocState.COMPLETED and result.method == "ocr"
    assert [(a.method, a.status) for a in result.attempts] == [
        ("native_pdf", AttemptStatus.REJECTED),
        ("ocr", AttemptStatus.SUCCESS),
    ]
    assert "text_sanity" in result.attempts[0].reason
