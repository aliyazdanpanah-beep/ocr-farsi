"""Whole-pipeline tests through `run_process`, using real files and fake OCR/AI engines."""

import json
from pathlib import Path

import pytest

from conftest import FakeAI, FakeOCR, raising
from helpers import (
    EN_SENTENCE, FA_LONG, FA_SENTENCE, make_docx, make_image, make_scanned_pdf, make_text_pdf, make_xlsx,
)
from parsextract.app import run_process
from parsextract.core.ai_endpoints import AIEndpoint
from parsextract.core.models import DocState
from parsextract.extractors import default_extractors
from parsextract.output.schemas import validate_output_dict
from parsextract.pipeline.strategy import Registry
from parsextract.reporting.logger import ConsoleReporter, RecordingReporter

SECRET = "sk-integration-secret-0123456789"


def registry(config, ocr=None, ai=None):
    config.ocr.providers = ["fake-ocr"] if ocr else []
    return Registry(default_extractors(), {"fake-ocr": ocr} if ocr else {}, {"fake-ai": ai} if ai else {})


def populate(data: Path) -> None:
    (data / "sub").mkdir()
    (data / "notes.txt").write_text(FA_LONG, encoding="utf-8")
    (data / "readme.md").write_text("# عنوان\n\n" + FA_LONG, encoding="utf-8")
    make_docx(data / "contract.docx", [FA_LONG], [["نام", "مبلغ"], ["علی", "۱۰۰"]])
    make_xlsx(data / "sub" / "sheet.xlsx", {"فروش": [["محصول", "تعداد"], ["کتاب", 5]]})
    make_text_pdf(data / "report.pdf", [FA_SENTENCE, EN_SENTENCE])
    make_scanned_pdf(data / "scan.pdf", pages=2)
    make_image(data / "photo.png")


def read(config, rel: str) -> dict:
    return json.loads((config.output_path / rel).read_text(encoding="utf-8"))


def test_full_run_produces_one_valid_json_per_document(project, config):
    populate(project / "data")
    (project / "data" / "broken.pdf").write_bytes(b"not really a pdf")
    (project / "data" / "tool.exe").write_bytes(b"MZ\x90\x00")
    ocr = FakeOCR("متن بازشناسی شده توسط موتور OCR برای این صفحه از سند")
    summary, results = run_process(config, registry=registry(config, ocr=ocr))

    outputs = sorted(p.relative_to(config.output_path).as_posix() for p in config.output_path.rglob("*.json"))
    assert outputs == ["broken.json", "contract.json", "notes.json", "photo.json", "readme.json",
                       "report.json", "scan.json", "sub/sheet.json"]
    for rel in outputs:
        validate_output_dict(read(config, rel))

    assert (summary.total_files, summary.processable, summary.unsupported) == (9, 8, 1)
    assert (summary.success, summary.failed) == (7, 1)
    assert summary.by_kind == {"native": 5, "ocr": 2, "ai": 0}
    assert summary.success_rate == pytest.approx(7 / 8)

    assert read(config, "notes.json")["extraction"]["method"] == "text"
    assert read(config, "contract.json")["content"]["pages"][0]["text"].count("|") == 2  # one separator per table row
    scan = read(config, "scan.json")
    assert scan["extraction"]["method"] == "ocr"
    assert [a["status"] for a in scan["extraction"]["attempts"]] == ["rejected", "success"]
    assert scan["language"] == "fa" and scan["metrics"]["total_pages"] == 2
    broken = read(config, "broken.json")
    assert broken["status"] == "failed" and broken["errors"][0]["code"] == "corrupt_file"


def test_inputs_are_never_modified_or_deleted(project, config):
    populate(project / "data")
    before = {p: p.read_bytes() for p in (project / "data").rglob("*") if p.is_file()}
    run_process(config, registry=registry(config, ocr=FakeOCR(FA_LONG)))
    after = {p: p.read_bytes() for p in (project / "data").rglob("*") if p.is_file()}
    assert before == after


def test_one_failing_document_does_not_stop_the_others(project, config):
    data = project / "data"
    (data / "a_bad.pdf").write_bytes(b"garbage")
    make_scanned_pdf(data / "b_scan.pdf")
    (data / "c_good.txt").write_text(FA_LONG, encoding="utf-8")
    ocr = FakeOCR(error=raising("ocr_failed", "engine crashed"))
    summary, results = run_process(config, registry=registry(config, ocr=ocr))
    by_name = {r.info.relative_path: r.status for r in results}
    assert by_name == {"a_bad.pdf": DocState.FAILED, "b_scan.pdf": DocState.FAILED, "c_good.txt": DocState.COMPLETED}
    assert (config.output_path / "c_good.json").exists()
    assert summary.success == 1 and summary.failed == 2


def test_empty_data_folder(project, config):
    summary, results = run_process(config, registry=registry(config))
    assert results == [] and summary.total_files == 0 and summary.success_rate is None


def test_unsupported_files_get_no_output_but_are_reported(project, config):
    (project / "data" / "a.exe").write_bytes(b"MZ")
    (project / "data" / "b.txt").write_text(FA_LONG, encoding="utf-8")
    rep = RecordingReporter()
    summary, _ = run_process(config, rep, registry(config))
    assert summary.unsupported == 1 and summary.success == 1
    assert not (config.output_path / "a.json").exists()
    scan = next(p for e, p in rep.events if e == "scan_done")
    assert scan["unsupported"] == ["a.exe"] and scan["processable"] == 1


def test_name_collision_in_same_folder(project, config):
    (project / "data" / "report.txt").write_text(FA_LONG, encoding="utf-8")
    make_docx(project / "data" / "report.docx", [FA_LONG])
    run_process(config, registry=registry(config))
    assert sorted(p.name for p in config.output_path.glob("*.json")) == ["report.docx.json", "report.txt.json"]
    assert sorted(p.name for p in config.output_path.glob("*.md")) == ["report.docx.md", "report.txt.md"]


def test_rerun_overwrites_outputs_cleanly(project, config):
    (project / "data" / "a.txt").write_text(FA_LONG, encoding="utf-8")
    run_process(config, registry=registry(config))
    (project / "data" / "a.txt").write_text(FA_LONG + " اضافه", encoding="utf-8")
    run_process(config, registry=registry(config))
    assert "اضافه" in read(config, "a.json")["content"]["pages"][0]["text"]
    assert "اضافه" in (config.output_path / "a.md").read_text(encoding="utf-8")
    assert sorted(p.name for p in config.output_path.iterdir()) == ["a.json", "a.md"]


def test_ai_is_never_called_unless_enabled(project, config):
    make_scanned_pdf(project / "data" / "s.pdf")
    ai = FakeAI(FA_LONG)
    summary, _ = run_process(config, registry=registry(config, ocr=FakeOCR(""), ai=ai))
    assert ai.calls == 0 and summary.failed == 1 and summary.api_calls == 0


def test_ai_fallback_when_enabled_counts_api_calls(project, config):
    make_scanned_pdf(project / "data" / "s.pdf", pages=2)
    config.ai.enabled = True
    ai = FakeAI(FA_LONG)
    summary, results = run_process(config, registry=registry(config, ocr=FakeOCR(""), ai=ai))
    assert ai.calls == 1 and summary.by_kind["ai"] == 1 and summary.api_calls == 2
    assert read(config, "s.json")["extraction"]["method"] == "ai"


def test_run_report_is_persisted(project, config):
    (project / "data" / "a.txt").write_text(FA_LONG, encoding="utf-8")
    run_process(config, registry=registry(config))
    saved = json.loads((config.logs_path / "last_run.json").read_text(encoding="utf-8"))
    assert saved["summary"]["success"] == 1 and saved["documents"][0]["path"] == "a.txt"


def test_api_key_never_appears_in_logs_outputs_or_terminal(project, config, capsys):
    config.ai_endpoints = [AIEndpoint(1, "ai1", "https://api.example.com/v1", SECRET, "m")]
    config.ai.enabled = True
    make_scanned_pdf(project / "data" / "s.pdf")
    make_text_pdf(project / "data" / "ok.pdf", [FA_LONG])
    leaky = FakeAI(error=raising("ai1_http_400", f"bad request, key={SECRET} rejected"))
    log = config.logs_path / "run.jsonl"
    reporter = ConsoleReporter(log_path=log, verbose=True, level="DEBUG", secrets=config.secrets)
    run_process(config, reporter, registry(config, ocr=FakeOCR(""), ai=leaky))
    reporter.close()

    everything = capsys.readouterr().out + capsys.readouterr().err + log.read_text(encoding="utf-8")
    for path in list(config.output_path.rglob("*")) + list(config.logs_path.glob("*.json")):
        if path.is_file():
            everything += path.read_text(encoding="utf-8")
    assert SECRET not in everything and "integration-secret" not in everything
    assert "***REDACTED***" in everything


def test_jsonl_log_has_one_record_per_event_with_document_context(project, config):
    (project / "data" / "a.txt").write_text(FA_LONG, encoding="utf-8")
    log = config.logs_path / "run.jsonl"
    reporter = ConsoleReporter(log_path=log, level="DEBUG")
    run_process(config, reporter, registry(config))
    reporter.close()
    records = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    events = {r["event"] for r in records}
    assert {"scan_start", "scan_done", "stage_start", "validation", "document_end"} <= events
    assert any(r["document"] == "a.txt" for r in records)
    assert all({"ts", "level", "event", "message"} <= set(r) for r in records)


def test_nested_output_dir_inside_data_is_not_rescanned(project, config):
    config.paths.output_dir = "data/out"
    (project / "data" / "a.txt").write_text(FA_LONG, encoding="utf-8")
    run_process(config, registry=registry(config))
    summary, _ = run_process(config, registry=registry(config))
    assert summary.total_files == 1
