import json
from pathlib import Path

import pytest

from parsextract.core.models import (
    Attempt,
    AttemptStatus,
    DocState,
    DocumentResult,
    FileInfo,
    PageContent,
    StageKind,
)
from parsextract.output.json_writer import JsonWriter, plan_output_names
from parsextract.output.schemas import SchemaError, to_json_dict, validate_output_dict
from parsextract.reporting.summary import (
    build_summary,
    format_rate,
    format_summary,
    load_last_run,
    save_last_run,
    summary_from_dict,
)


def finfo(rel: str, fmt="pdf", pages=None) -> FileInfo:
    return FileInfo(Path(rel), rel, fmt, 10, "a" * 64, page_count=pages)


def ok(rel="a.pdf", kind=StageKind.NATIVE, text="متن فارسی نمونه", pages=1) -> DocumentResult:
    return DocumentResult(
        info=finfo(rel), document_id="id1", status=DocState.COMPLETED,
        attempts=[Attempt("native_pdf", "pypdf", AttemptStatus.SUCCESS, internal_score=0.98)],
        pages=[PageContent(i, text, None, "native_pdf") for i in range(1, pages + 1)],
        method="native_pdf", provider="pypdf", kind=kind, methods_used=["native_pdf"],
        language="fa", total_pages=pages, duration_ms=12,
    )


def failed(rel="b.pdf") -> DocumentResult:
    return DocumentResult(
        info=finfo(rel), document_id="id2", status=DocState.FAILED,
        errors=[{"code": "all_methods_failed", "message": "nothing worked"}],
    )


def unsupported(rel="c.exe") -> DocumentResult:
    return DocumentResult(info=finfo(rel, None), document_id="id3", status=DocState.UNSUPPORTED,
                          errors=[{"code": "unsupported_format", "message": "no"}])


class TestSchema:
    def test_success_document_matches_contract(self):
        data = to_json_dict(ok())
        validate_output_dict(data)
        assert data["schema_version"] == "1.1" and data["status"] == "success"
        assert data["content"]["pages"][0] == {
            "page_number": 1,
            "text": "متن فارسی نمونه",
            "text_raw": "متن فارسی نمونه",
            "confidence": None,
            "method": "native_pdf",
            "meta": None,
        }
        assert data["metrics"] == {"total_pages": 1, "processed_pages": 1, "failed_pages": 0, "duration_ms": 12}
        assert data["extraction"]["attempts"][0]["internal_quality_score"] == 0.98

    def test_failed_document_has_structured_error(self):
        data = to_json_dict(failed())
        validate_output_dict(data)
        assert data["status"] == "failed" and data["content"]["pages"] == [] and data["errors"]

    def test_validator_rejects_bad_documents(self):
        good = to_json_dict(ok())
        broken = [
            {**good, "schema_version": "9"},
            {**good, "status": "weird"},
            {k: v for k, v in good.items() if k != "source"},
            {**good, "content": {"pages": [{"page_number": 1, "text": 5, "confidence": None}]}},
            {**good, "content": {"pages": [{"page_number": 1, "text": "x", "confidence": None}]}},
            {**to_json_dict(failed()), "errors": []},
        ]
        for data in broken:
            with pytest.raises(SchemaError):
                validate_output_dict(data)

    def test_confidence_is_null_unless_engine_provided(self):
        r = ok()
        r.pages[0].confidence = 0.91
        assert to_json_dict(r)["content"]["pages"][0]["confidence"] == 0.91
        assert to_json_dict(ok())["content"]["pages"][0]["confidence"] is None

    def test_text_raw_is_preserved_next_to_normalised_text(self):
        r = ok(text="می\u200cشود")
        r.pages[0].text_raw = "می شود"
        data = to_json_dict(r)
        validate_output_dict(data)
        page = data["content"]["pages"][0]
        assert page["text"] == "می\u200cشود" and page["text_raw"] == "می شود"


class TestWriter:
    def test_mirrors_structure_and_uses_same_name(self, tmp_path):
        infos = [finfo("contract.pdf"), finfo("sub/dir/report.docx", "docx")]
        plan = plan_output_names(infos)
        assert plan == {"contract.pdf": "contract.json", "sub/dir/report.docx": "sub/dir/report.json"}

    def test_name_collisions_keep_the_extension(self):
        plan = plan_output_names([finfo("a/report.pdf"), finfo("a/report.docx", "docx"), finfo("b/report.pdf")])
        assert plan["a/report.pdf"] == "a/report.pdf.json"
        assert plan["a/report.docx"] == "a/report.docx.json"
        assert plan["b/report.pdf"] == "b/report.json"  # different folder: no collision

    def test_writes_utf8_json_without_escaping_persian(self, tmp_path):
        result = ok("notes.txt")
        path = JsonWriter(tmp_path / "out", [result.info]).write(result)
        raw = path.read_text(encoding="utf-8")
        assert "متن فارسی نمونه" in raw and "\\u" not in raw
        assert json.loads(raw)["document_id"] == "id1"

    def test_write_is_atomic_no_temp_files_left(self, tmp_path):
        result = ok()
        JsonWriter(tmp_path / "out", [result.info]).write(result)
        assert [p.name for p in (tmp_path / "out").iterdir()] == ["a.json"]

    def test_failed_write_leaves_previous_file_intact_and_no_tmp(self, tmp_path, monkeypatch):
        writer = JsonWriter(tmp_path / "out", [ok().info])
        target = writer.write(ok(text="original text content here"))
        monkeypatch.setattr("parsextract.output.json_writer.os.replace", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
        with pytest.raises(OSError):
            writer.write(ok(text="new text"))
        assert "original text content here" in target.read_text(encoding="utf-8")
        assert [p.name for p in (tmp_path / "out").iterdir()] == ["a.json"]

    def test_never_writes_outside_output_dir(self, tmp_path):
        evil = ok("../../escape.pdf")
        writer = JsonWriter(tmp_path / "out", [evil.info])
        with pytest.raises(Exception):
            writer.write(evil)
        assert not (tmp_path / "escape.json").exists()


class TestSummary:
    def test_counts_and_rate(self):
        results = [ok("a.pdf"), ok("b.pdf", StageKind.OCR), failed(), unsupported()]
        s = build_summary(results, 1.234)
        assert (s.total_files, s.processable, s.unsupported, s.success, s.failed) == (4, 3, 1, 2, 1)
        assert s.by_kind == {"native": 1, "ocr": 1, "ai": 0}
        assert s.success_rate == pytest.approx(2 / 3)
        assert s.duration_s == 1.23

    def test_unsupported_files_are_not_in_the_denominator(self):
        s = build_summary([ok(), unsupported(), unsupported("d.exe")], 0)
        assert s.processable == 1 and format_rate(s) == "100%"

    def test_rate_never_rounds_up_to_100(self):
        s = build_summary([ok(f"{i}.pdf") for i in range(199)] + [failed()], 0)
        assert format_rate(s) == "99.5%"
        s = build_summary([ok(f"{i}.pdf") for i in range(999)] + [failed()], 0)
        assert format_rate(s) == "99.9%"

    def test_no_processable_files(self):
        s = build_summary([unsupported()], 0)
        assert s.success_rate is None and "n/a" in format_rate(s)
        assert "n/a" in format_summary(s)

    def test_api_calls_and_pages(self):
        r = ok(pages=3)
        r.attempts[0].api_calls = 3
        s = build_summary([r, failed()], 0)
        assert s.api_calls == 3 and s.pages_processed == 3

    def test_format_summary_text(self):
        text = format_summary(build_summary([ok(), failed()], 2), "output")
        assert "PROCESSING SUMMARY" in text and "Success rate: 50%" in text and "1 of 2 processable" in text
        assert "Output: output" in text

    def test_last_run_roundtrip(self, tmp_path):
        results = [ok(), failed()]
        summary = build_summary(results, 3)
        save_last_run(tmp_path / "logs", summary, results, "0.1.0")
        data = load_last_run(tmp_path / "logs")
        assert data["version"] == "0.1.0"
        restored = summary_from_dict(data)
        assert (restored.success, restored.failed) == (1, 1)
        failed_doc = next(d for d in data["documents"] if d["status"] == "FAILED")
        assert failed_doc["reason"] == "nothing worked"

    def test_load_last_run_missing_or_corrupt(self, tmp_path):
        assert load_last_run(tmp_path) is None
        (tmp_path / "last_run.json").write_text("{not json")
        assert load_last_run(tmp_path) is None
