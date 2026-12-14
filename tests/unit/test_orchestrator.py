"""Fallback behaviour, driven by fake engines so no real OCR/AI/network is involved."""

from pathlib import Path

import pytest

from conftest import FakeAI, FakeOCR, raising
from helpers import FA_LONG, make_scanned_pdf, make_text_pdf
from parsextract.core.ai_endpoints import AIEndpoint
from parsextract.core.config import Config
from parsextract.core.models import AttemptStatus, DocState, ExtractionResult, PageContent, StageKind
from parsextract.extractors import default_extractors
from parsextract.pipeline.orchestrator import Orchestrator
from parsextract.pipeline.strategy import Registry, build_chain
from parsextract.reporting.logger import RecordingReporter
from parsextract.validation.quality import QualityValidator


def build(config: Config, ocr=None, ai=None, enable_ai=False):
    config.ai.enabled = enable_ai
    config.ocr.providers = ["fake-ocr"] if ocr else []
    registry = Registry(
        extractors=default_extractors(),
        ocr_providers={"fake-ocr": ocr} if ocr else {},
        ai_providers={"fake-ai": ai} if ai else {},
    )
    reporter = RecordingReporter()
    return Orchestrator(config, registry, QualityValidator(config.validation), reporter), reporter


def statuses(result):
    return [(a.method, a.status) for a in result.attempts]


def test_stage_one_success_stops_the_chain(project, config, info_for):
    ocr = FakeOCR(FA_LONG)
    orch, _ = build(config, ocr=ocr)
    p = make_text_pdf(project / "data" / "a.pdf", [FA_LONG])
    result = orch.process_document(info_for(p))
    assert result.status == DocState.COMPLETED and result.method == "native_pdf"
    assert result.kind == StageKind.NATIVE
    assert statuses(result) == [("native_pdf", AttemptStatus.SUCCESS)]
    assert ocr.calls == []  # never invoked


def test_native_rejected_then_ocr_succeeds(project, config, info_for):
    ocr = FakeOCR(FA_LONG)
    orch, rep = build(config, ocr=ocr)
    p = make_scanned_pdf(project / "data" / "s.pdf", pages=1)
    result = orch.process_document(info_for(p))
    assert result.status == DocState.COMPLETED and result.method == "ocr" and result.kind == StageKind.OCR
    assert statuses(result) == [("native_pdf", AttemptStatus.REJECTED), ("ocr", AttemptStatus.SUCCESS)]
    assert "empty" in result.attempts[0].reason
    assert result.provider == "fake-ocr" and result.language == "fa"
    fallback_flags = [p["fallback"] for e, p in rep.events if e == "stage_start"]
    assert fallback_flags == [False, True]


def test_everything_fails_gives_structured_failure(project, config, info_for):
    orch, _ = build(config, ocr=FakeOCR(""), ai=FakeAI(""), enable_ai=True)
    p = make_scanned_pdf(project / "data" / "s.pdf", pages=1)
    result = orch.process_document(info_for(p))
    assert result.status == DocState.FAILED and result.pages == []
    assert result.errors[0]["code"] == "all_methods_failed"
    assert len(result.errors[0]["details"]) == 3
    assert [a.status for a in result.attempts] == [AttemptStatus.REJECTED] * 3


def test_technical_error_falls_through(project, config, info_for):
    ocr = FakeOCR(error=raising("ocr_failed", "tesseract crashed"))
    ai = FakeAI(FA_LONG)
    orch, _ = build(config, ocr=ocr, ai=ai, enable_ai=True)
    p = make_scanned_pdf(project / "data" / "s.pdf", pages=1)
    result = orch.process_document(info_for(p))
    assert result.status == DocState.COMPLETED and result.method == "ai" and result.kind == StageKind.AI
    assert statuses(result)[1] == ("ocr", AttemptStatus.ERROR)
    assert "ocr_failed" in result.attempts[1].reason
    assert result.attempts[2].api_calls == 1


def test_unexpected_exception_in_engine_is_contained(project, config, info_for):
    orch, _ = build(config, ocr=FakeOCR(error=ZeroDivisionError("kaboom")))
    p = make_scanned_pdf(project / "data" / "s.pdf", pages=1)
    result = orch.process_document(info_for(p))
    assert result.status == DocState.FAILED
    assert result.attempts[1].status == AttemptStatus.ERROR and "ZeroDivisionError" in result.attempts[1].reason


def test_ai_disabled_is_recorded_as_skipped_and_never_called(project, config, info_for):
    ai = FakeAI(FA_LONG)
    orch, rep = build(config, ocr=FakeOCR(""), ai=ai, enable_ai=False)
    p = make_scanned_pdf(project / "data" / "s.pdf", pages=1)
    result = orch.process_document(info_for(p))
    assert result.status == DocState.FAILED and ai.calls == 0
    skipped = [a for a in result.attempts if a.status == AttemptStatus.SKIPPED]
    assert skipped and "disabled" in skipped[0].reason
    assert "external_send" not in rep.names()


def test_ai_without_key_is_skipped(project, config, info_for):
    ai = FakeAI(FA_LONG, configured=False)
    orch, _ = build(config, ocr=FakeOCR(""), ai=ai, enable_ai=True)
    result = orch.process_document(info_for(make_scanned_pdf(project / "data" / "s.pdf")))
    assert ai.calls == 0
    assert any("incomplete" in (a.reason or "") for a in result.attempts)


def test_external_send_is_reported_when_ai_runs(project, config, info_for):
    orch, rep = build(config, ocr=FakeOCR(""), ai=FakeAI(FA_LONG), enable_ai=True)
    result = orch.process_document(info_for(make_scanned_pdf(project / "data" / "s.pdf")))
    assert result.status == DocState.COMPLETED
    sends = [p for e, p in rep.events if e == "external_send"]
    assert sends and sends[0]["provider"] == "fake-ai"


def test_unavailable_ocr_engine_is_skipped_with_reason(project, config, info_for):
    orch, _ = build(config, ocr=FakeOCR(FA_LONG, available=False))
    result = orch.process_document(info_for(make_scanned_pdf(project / "data" / "s.pdf")))
    assert result.status == DocState.FAILED
    ocr_attempt = next(a for a in result.attempts if a.method == "ocr")
    assert ocr_attempt.status == AttemptStatus.SKIPPED and "not installed" in ocr_attempt.reason


def test_image_with_no_runnable_stage_fails_clearly(project, config, info_for):
    from helpers import make_image

    orch, _ = build(config, ocr=FakeOCR(FA_LONG, available=False))
    result = orch.process_document(info_for(make_image(project / "data" / "i.png")))
    assert result.status == DocState.FAILED and result.errors[0]["code"] == "no_available_method"


def test_image_goes_straight_to_ocr(project, config, info_for):
    from helpers import make_image

    orch, _ = build(config, ocr=FakeOCR(FA_LONG))
    result = orch.process_document(info_for(make_image(project / "data" / "i.png")))
    assert result.status == DocState.COMPLETED and [a.method for a in result.attempts] == ["ocr"]


def test_docx_never_uses_ocr(project, config, info_for):
    from helpers import make_docx

    ocr = FakeOCR(FA_LONG)
    orch, _ = build(config, ocr=ocr)
    p = make_docx(project / "data" / "e.docx", [""])  # nothing extractable
    result = orch.process_document(info_for(p))
    assert result.status == DocState.FAILED and ocr.calls == []
    assert [a.method for a in result.attempts] == ["docx"]


def test_partial_pdf_only_ocrs_the_bad_pages_and_merges(project, config, info_for):
    # page 2 has no text layer, the others do: OCR must be asked for page 2 only.
    p = make_text_pdf(project / "data" / "mixed.pdf", [FA_LONG, "", FA_LONG])
    ocr = FakeOCR({2: "متن بازشناسی‌شده با OCR برای صفحه دوم سند"})
    orch, _ = build(config, ocr=ocr)
    config.validation.max_empty_page_ratio = 0.2
    info = info_for(p)
    result = orch.process_document(info)
    assert result.status == DocState.COMPLETED
    assert ocr.calls == [[2]]
    assert [pg.page_number for pg in result.pages] == [1, 2, 3]
    assert [pg.method for pg in result.pages] == ["native_pdf", "ocr", "native_pdf"]
    assert result.methods_used == ["native_pdf", "ocr"]


def test_garbled_native_output_is_discarded_not_merged(project, config, info_for, monkeypatch):
    """A doc-level failure (garbage characters) must not leak into the final result."""
    garbage = ExtractionResult(
        pages=[PageContent(1, "�" * 60 + " text here")], method="native_pdf", provider="pypdf", expected_pages=1
    )
    orch, _ = build(config, ocr=FakeOCR(FA_LONG))
    native = orch.registry.extractors[0]
    monkeypatch.setattr(native, "extract", lambda info, ctx: garbage)
    p = make_text_pdf(project / "data" / "g.pdf", [FA_LONG])
    result = orch.process_document(info_for(p))
    assert result.status == DocState.COMPLETED and result.methods_used == ["ocr"]
    assert "�" not in result.pages[0].text


def test_unsupported_and_broken_files_short_circuit(project, config, info_for):
    orch, rep = build(config)
    bad = project / "data" / "broken.pdf"
    bad.write_bytes(b"nope")
    result = orch.process_document(info_for(bad))
    assert result.status == DocState.FAILED and result.errors[0]["code"] == "corrupt_file"
    exe = project / "data" / "x.exe"
    exe.write_bytes(b"MZ")
    assert orch.unsupported_result(info_for(exe)).status == DocState.UNSUPPORTED


def test_process_document_never_raises(project, config, info_for, monkeypatch):
    orch, _ = build(config)
    monkeypatch.setattr("parsextract.pipeline.orchestrator.build_chain", lambda *a: 1 / 0)
    p = project / "data" / "a.txt"
    p.write_text(FA_LONG, encoding="utf-8")
    result = orch.process_document(info_for(p))
    assert result.status == DocState.FAILED and result.errors[0]["code"] == "internal_error"


def test_secrets_are_redacted_from_error_messages(project, config, info_for):
    config.ai_endpoints = [AIEndpoint(1, "ai1", "https://api.example.com/v1", "sk-supersecretvalue12345", "m")]
    ocr = FakeOCR(error=raising("ocr_failed", "request used key sk-supersecretvalue12345"))
    orch, _ = build(config, ocr=ocr)
    result = orch.process_document(info_for(make_scanned_pdf(project / "data" / "s.pdf")))
    assert all("supersecret" not in (a.reason or "") for a in result.attempts)


# -- ai-only strategy tests -----------------------------------------------------------

def test_build_chain_ai_only_skips_native_and_ocr(project, config, info_for):
    """With ai_only=True, build_chain must return only AI stages, no native or OCR."""
    config.ai.ai_only = True
    config.ai.enabled = True
    ai = FakeAI("متن از هوش مصنوعی")
    registry = Registry(
        extractors=default_extractors(),
        ocr_providers={},
        ai_providers={"fake-ai": ai},
    )
    info = info_for(make_text_pdf(project / "data" / "a.pdf", ["متن تست"]))

    stages = build_chain(info, config, registry)

    assert len(stages) == 1
    assert stages[0].kind == StageKind.AI
    assert stages[0].method == "ai"
    assert stages[0].provider == "fake-ai"
    assert stages[0].skip_reason is None


def test_build_chain_ai_only_for_image_skips_ocr(project, config, info_for):
    """With ai_only=True, image files go straight to AI (no OCR)."""
    from helpers import make_image

    config.ai.ai_only = True
    config.ai.enabled = True
    ai = FakeAI("متن از تصویر")
    registry = Registry(
        extractors=default_extractors(),
        ocr_providers={},
        ai_providers={"fake-ai": ai},
    )
    info = info_for(make_image(project / "data" / "i.png"))

    stages = build_chain(info, config, registry)

    assert len(stages) == 1
    assert stages[0].kind == StageKind.AI
    assert stages[0].method == "ai"
    assert stages[0].provider == "fake-ai"


def test_build_chain_default_still_includes_native_and_ocr(project, config, info_for):
    """Default behaviour (ai_only=False) must remain unchanged: native -> OCR -> AI."""
    config.ai.ai_only = False
    config.ai.enabled = True
    ai = FakeAI("متن از هوش مصنوعی")
    ocr = FakeOCR("متن از OCR")
    registry = Registry(
        extractors=default_extractors(),
        ocr_providers={"fake-ocr": ocr},
        ai_providers={"fake-ai": ai},
    )
    info = info_for(make_text_pdf(project / "data" / "a.pdf", ["متن تست"]))

    stages = build_chain(info, config, registry)

    kinds = [s.kind for s in stages]
    assert StageKind.NATIVE in kinds
    assert StageKind.OCR in kinds
    assert StageKind.AI in kinds


def test_build_chain_ai_only_with_disabled_ai_still_skips_native_ocr(project, config, info_for):
    """Even if AI is disabled, ai_only=True must not add native/OCR stages."""
    config.ai.ai_only = True
    config.ai.enabled = False
    registry = Registry(
        extractors=default_extractors(),
        ocr_providers={},
        ai_providers={},
    )
    info = info_for(make_text_pdf(project / "data" / "a.pdf", ["متن تست"]))

    stages = build_chain(info, config, registry)

    assert len(stages) == 1
    assert stages[0].kind == StageKind.AI
    assert stages[0].skip_reason == "disabled (enable with --ai or ai.enabled = true)"


# -- scanned pages inside an otherwise textual PDF -------------------------------------
# Validation tolerates up to `max_empty_page_ratio` empty pages, but such pages must still be
# offered to the local OCR engine instead of silently ending up empty in the output.

def _mixed_pdf(project, empty_pages=(3,), total=5):
    pages = ["" if n in empty_pages else FA_LONG for n in range(1, total + 1)]
    return make_text_pdf(project / "data" / "mixed.pdf", pages)


def test_empty_pages_below_ratio_are_still_sent_to_ocr(project, config, info_for):
    ocr = FakeOCR({3: "متن بازشناسی‌شده با OCR برای صفحه سوم سند"})
    orch, _ = build(config, ocr=ocr)
    assert config.validation.max_empty_page_ratio == 0.3  # 1 of 5 pages (20%) is within the tolerance
    result = orch.process_document(info_for(_mixed_pdf(project)))
    assert result.status == DocState.COMPLETED
    assert ocr.calls == [[3]]
    assert [pg.method for pg in result.pages] == ["native_pdf", "native_pdf", "ocr", "native_pdf", "native_pdf"]
    assert result.methods_used == ["native_pdf", "ocr"]
    assert result.method == "ocr"
    assert statuses(result) == [("native_pdf", AttemptStatus.SUCCESS), ("ocr", AttemptStatus.SUCCESS)]


def test_genuinely_blank_page_keeps_native_result(project, config, info_for):
    ocr = FakeOCR("")  # OCR finds nothing on the blank page either
    orch, _ = build(config, ocr=ocr)
    result = orch.process_document(info_for(_mixed_pdf(project)))
    assert result.status == DocState.COMPLETED
    assert ocr.calls == [[3]]
    assert len(result.pages) == 5 and result.pages[2].text.strip() == ""
    assert result.methods_used[0] == "native_pdf"


def test_ocr_failure_after_a_passed_native_stage_keeps_native_result(project, config, info_for):
    ocr = FakeOCR(error=raising("ocr_failed", "tesseract crashed"))
    orch, _ = build(config, ocr=ocr)
    result = orch.process_document(info_for(_mixed_pdf(project)))
    assert result.status == DocState.COMPLETED and result.method == "native_pdf"
    assert result.methods_used == ["native_pdf"]
    assert statuses(result) == [
        ("native_pdf", AttemptStatus.SUCCESS),
        ("ocr", AttemptStatus.ERROR),
        ("ai", AttemptStatus.SKIPPED),  # AI is disabled by default
    ]


def test_passed_document_is_never_sent_to_ai_for_its_empty_pages(project, config, info_for):
    # OCR finds nothing on the blank page: the passed document is finished, AI is never reached.
    ai = FakeAI(FA_LONG)
    orch, rep = build(config, ocr=FakeOCR(""), ai=ai, enable_ai=True)
    result = orch.process_document(info_for(_mixed_pdf(project)))
    assert result.status == DocState.COMPLETED
    assert ai.calls == 0 and "external_send" not in rep.names()


def test_ai_is_skipped_when_ocr_fails_on_an_already_passed_document(project, config, info_for):
    ai = FakeAI(FA_LONG)
    ocr = FakeOCR(error=raising("ocr_failed", "tesseract crashed"))
    orch, rep = build(config, ocr=ocr, ai=ai, enable_ai=True)
    result = orch.process_document(info_for(_mixed_pdf(project)))
    assert result.status == DocState.COMPLETED and result.method == "native_pdf"
    assert ai.calls == 0 and "external_send" not in rep.names()
    ai_attempt = next(a for a in result.attempts if a.method == "ai")
    assert ai_attempt.status == AttemptStatus.SKIPPED and "already passed" in ai_attempt.reason


def test_without_ocr_a_mostly_textual_pdf_still_completes(project, config, info_for):
    orch, _ = build(config)  # no OCR engine configured at all
    result = orch.process_document(info_for(_mixed_pdf(project)))
    assert result.status == DocState.COMPLETED and result.methods_used == ["native_pdf"]
    assert statuses(result) == [("native_pdf", AttemptStatus.SUCCESS)]


# ---------------------------------------------------------------------------------------
# Two local OCR engines in a row (e.g. `process --bina`: Bina first, Tesseract behind it).
# An OCR engine whose output passed validation is final; only a rejected or failed engine
# hands over to the next one. Native extraction is different: its empty pages are still
# offered to OCR even though the document passed.
# ---------------------------------------------------------------------------------------
def build_two_ocr(config: Config, first, second, ai=None, enable_ai=False):
    config.ai.enabled = enable_ai
    config.ocr.providers = ["bina", "tesseract"]
    registry = Registry(
        extractors=default_extractors(),
        ocr_providers={"bina": first, "tesseract": second},
        ai_providers={"fake-ai": ai} if ai else {},
    )
    reporter = RecordingReporter()
    return Orchestrator(config, registry, QualityValidator(config.validation), reporter), reporter


def ocr_attempts(result):
    return [(a.provider, a.status) for a in result.attempts if a.method == "ocr"]


def scanned(project, pages=5):
    return make_scanned_pdf(project / "data" / "scan.pdf", pages=pages)


class TestOcrChainStopsAfterAValidatedOcr:
    def test_a_clean_first_ocr_means_the_second_never_runs(self, project, config, info_for):
        bina, tesseract = FakeOCR(FA_LONG), FakeOCR(FA_LONG)
        orch, _ = build_two_ocr(config, bina, tesseract)
        result = orch.process_document(info_for(scanned(project, pages=3)))
        assert result.status == DocState.COMPLETED and result.kind == StageKind.OCR
        assert bina.calls == [[1, 2, 3]] and tesseract.calls == []
        assert ocr_attempts(result) == [("bina", AttemptStatus.SUCCESS)]

    def test_passing_with_a_few_blank_pages_is_still_final(self, project, config, info_for):
        # 1 of 5 pages (20%) is empty: within max_empty_page_ratio, so the document passes, yet
        # report.bad_pages is not empty. That must not send the pages to the second OCR engine.
        assert config.validation.max_empty_page_ratio == 0.3
        bina, tesseract = FakeOCR({n: FA_LONG for n in (1, 2, 4, 5)}), FakeOCR(FA_LONG)
        orch, _ = build_two_ocr(config, bina, tesseract)
        result = orch.process_document(info_for(scanned(project)))
        assert result.status == DocState.COMPLETED and result.method == "ocr"
        assert bina.calls == [[1, 2, 3, 4, 5]] and tesseract.calls == []
        assert ocr_attempts(result) == [("bina", AttemptStatus.SUCCESS)]
        assert len(result.pages) == 5 and result.pages[2].text.strip() == ""

    def test_a_rejected_first_ocr_hands_over_to_the_next(self, project, config, info_for):
        bina, tesseract = FakeOCR(""), FakeOCR(FA_LONG)
        orch, _ = build_two_ocr(config, bina, tesseract)
        result = orch.process_document(info_for(scanned(project, pages=3)))
        assert result.status == DocState.COMPLETED
        assert tesseract.calls == [[1, 2, 3]]
        assert ocr_attempts(result) == [("bina", AttemptStatus.REJECTED), ("tesseract", AttemptStatus.SUCCESS)]

    @pytest.mark.parametrize(
        ("first", "expected"),
        [
            (lambda: FakeOCR(error=raising("ocr_failed", "bina crashed")), AttemptStatus.ERROR),
            (lambda: FakeOCR(error=RuntimeError("boom")), AttemptStatus.ERROR),
            (lambda: FakeOCR(available=False), AttemptStatus.SKIPPED),
        ],
    )
    def test_a_failing_or_unavailable_first_ocr_does_not_stop_the_chain(self, project, config, info_for, first, expected):
        tesseract = FakeOCR(FA_LONG)
        orch, _ = build_two_ocr(config, first(), tesseract)
        result = orch.process_document(info_for(scanned(project, pages=3)))
        assert result.status == DocState.COMPLETED
        assert tesseract.calls == [[1, 2, 3]]
        assert ocr_attempts(result) == [("bina", expected), ("tesseract", AttemptStatus.SUCCESS)]

    def test_partial_pages_are_still_merged_across_the_two_engines(self, project, config, info_for):
        # Bina reads pages 1-3 but nothing on 4-5 (40% empty: rejected, but its good pages are kept);
        # Tesseract is asked for the missing pages only and the result is merged.
        bina = FakeOCR({1: FA_LONG, 2: FA_LONG, 3: FA_LONG})
        tesseract = FakeOCR({4: FA_LONG, 5: FA_LONG})
        orch, _ = build_two_ocr(config, bina, tesseract)
        result = orch.process_document(info_for(scanned(project)))
        assert result.status == DocState.COMPLETED
        assert bina.calls == [[1, 2, 3, 4, 5]] and tesseract.calls == [[4, 5]]
        assert [pg.page_number for pg in result.pages] == [1, 2, 3, 4, 5]
        assert all(pg.text.strip() for pg in result.pages)
        assert ocr_attempts(result) == [("bina", AttemptStatus.REJECTED), ("tesseract", AttemptStatus.SUCCESS)]

    def test_ai_still_runs_when_every_ocr_engine_is_rejected(self, project, config, info_for):
        ai = FakeAI(FA_LONG)
        orch, _ = build_two_ocr(config, FakeOCR(""), FakeOCR(""), ai=ai, enable_ai=True)
        result = orch.process_document(info_for(scanned(project, pages=2)))
        assert result.status == DocState.COMPLETED and result.method == "ai" and ai.calls == 1
        assert ocr_attempts(result) == [("bina", AttemptStatus.REJECTED), ("tesseract", AttemptStatus.REJECTED)]


class TestNativeEmptyPagesStillReachOcr:
    def test_empty_native_page_goes_to_the_first_ocr_only(self, project, config, info_for):
        bina, tesseract = FakeOCR({3: "متن بازشناسی‌شده با OCR برای صفحه سوم سند"}), FakeOCR(FA_LONG)
        orch, _ = build_two_ocr(config, bina, tesseract)
        result = orch.process_document(info_for(_mixed_pdf(project)))
        assert result.status == DocState.COMPLETED
        assert bina.calls == [[3]] and tesseract.calls == []
        assert [pg.method for pg in result.pages] == ["native_pdf", "native_pdf", "ocr", "native_pdf", "native_pdf"]
        assert ocr_attempts(result) == [("bina", AttemptStatus.SUCCESS)]

    def test_a_genuinely_blank_page_is_offered_to_ocr_once_not_twice(self, project, config, info_for):
        bina, tesseract = FakeOCR(""), FakeOCR("")
        orch, _ = build_two_ocr(config, bina, tesseract)
        result = orch.process_document(info_for(_mixed_pdf(project)))
        assert result.status == DocState.COMPLETED and len(result.pages) == 5
        assert bina.calls == [[3]] and tesseract.calls == []

    def test_a_failing_first_ocr_lets_the_next_one_try_the_empty_native_page(self, project, config, info_for):
        bina = FakeOCR(error=raising("ocr_failed", "bina crashed"))
        tesseract = FakeOCR({3: "متن بازشناسی‌شده با OCR برای صفحه سوم سند"})
        orch, _ = build_two_ocr(config, bina, tesseract)
        result = orch.process_document(info_for(_mixed_pdf(project)))
        assert result.status == DocState.COMPLETED and tesseract.calls == [[3]]
        assert result.pages[2].method == "ocr" and result.pages[2].text.strip()
        assert ocr_attempts(result) == [("bina", AttemptStatus.ERROR), ("tesseract", AttemptStatus.SUCCESS)]
