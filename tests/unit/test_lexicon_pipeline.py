"""The lexicon step inside the pipeline, the JSON contract, the run order and the terminal."""

from __future__ import annotations

import json

import pytest

from conftest import FakeAI, FakeOCR
from helpers import FA_LONG, make_docx, make_scanned_pdf, make_text_pdf, make_xlsx
from parsextract.app import run_process
from parsextract.cli.commands import EXIT_OK, main
from parsextract.core.models import DocState, LexiconReport, RunSummary
from parsextract.extractors import default_extractors
from parsextract.lexicon import LexiconService
from parsextract.output.schemas import SchemaError, to_json_dict, validate_output_dict
from parsextract.pipeline.orchestrator import Orchestrator
from parsextract.pipeline.strategy import Registry
from parsextract.reporting.logger import RecordingReporter
from parsextract.reporting.summary import build_summary, format_lexicon, format_percent, format_summary
from parsextract.validation.quality import QualityValidator

GARBAGE = "کچباکیونتان سپاکرگام خزآر نوبهت چینه مشخشبوبود وستقی"


def registry(ocr=None, ai=None) -> Registry:
    return Registry(
        extractors=default_extractors(),
        ocr_providers={"fake-ocr": ocr} if ocr else {},
        ai_providers={"fake-ai": ai} if ai else {},
    )


def orchestrator(config, reg=None, lexicon=True):
    reporter = RecordingReporter()
    service = LexiconService.from_config(config, reporter) if lexicon else None
    return Orchestrator(config, reg or registry(), QualityValidator(config.validation), reporter, service), reporter


# ---- orchestrator ---------------------------------------------------------------------------
def test_trusted_document_teaches_and_its_json_says_so(project, config, info_for):
    orch, _ = orchestrator(config)
    docx = make_docx(project / "data" / "a.docx", [FA_LONG])
    result = orch.process_document(info_for(docx))
    assert result.status == DocState.COMPLETED and result.lexicon.action == "learned"
    block = to_json_dict(result)["lexicon"]
    assert block["action"] == "learned" and block["new_words"] > 0 and "coverage" not in block


def test_ocr_result_is_measured_against_the_learned_dictionary(project, config, info_for):
    config.lexicon.min_words = 0
    config.ocr.providers = ["fake-ocr"]
    orch, _ = orchestrator(config, registry(ocr=FakeOCR(FA_LONG)))
    orch.process_document(info_for(make_docx(project / "data" / "a.docx", [FA_LONG])))
    result = orch.process_document(info_for(make_scanned_pdf(project / "data" / "s.pdf")))
    assert result.kind.value == "ocr"
    assert result.lexicon.action == "evaluated" and result.lexicon.coverage == 1.0
    assert to_json_dict(result)["lexicon"]["coverage"] == 1.0


def test_garbled_ai_output_scores_lower_than_clean_output(project, config, info_for):
    config.lexicon.min_words = 0
    config.ai.enabled = True
    config.ai.providers = ["fake-ai"]
    scans = {"good": make_scanned_pdf(project / "data" / "good.pdf"), "bad": make_scanned_pdf(project / "data" / "bad.pdf")}
    scores = {}
    for name, text in (("good", FA_LONG), ("bad", GARBAGE + " alkylamide 엔 災害")):
        config.ocr.providers = []
        orch, _ = orchestrator(config, registry(ai=FakeAI(text)))
        orch.process_document(info_for(make_docx(project / "data" / f"{name}.docx", [FA_LONG])))
        rep = orch.process_document(info_for(scans[name])).lexicon
        scores[name] = rep
    assert scores["good"].coverage == 1.0 and scores["bad"].coverage < 0.2
    assert scores["bad"].foreign_letter_ratio > scores["good"].foreign_letter_ratio == 0.0


def test_failed_documents_have_no_lexicon_block(project, config, info_for):
    orch, _ = orchestrator(config)
    broken = project / "data" / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4 not really a pdf")
    result = orch.process_document(info_for(broken))
    assert result.status == DocState.FAILED and result.lexicon is None and "lexicon" not in to_json_dict(result)


def test_pipeline_without_a_service_behaves_as_before(project, config, info_for):
    orch, _ = orchestrator(config, lexicon=False)
    result = orch.process_document(info_for(make_docx(project / "data" / "a.docx", [FA_LONG])))
    assert result.status == DocState.COMPLETED and result.lexicon is None
    assert not config.lexicon_path.exists()


def test_a_broken_dictionary_does_not_fail_the_document(project, config, info_for):
    (project / "lexicon").write_text("a file where the directory should be")
    orch, reporter = orchestrator(config)
    result = orch.process_document(info_for(make_docx(project / "data" / "a.docx", [FA_LONG])))
    assert result.status == DocState.COMPLETED and result.lexicon is None


def test_xlsx_cells_feed_the_dictionary(project, config, info_for):
    orch, _ = orchestrator(config)
    xlsx = make_xlsx(project / "data" / "t.xlsx", {"S": [["تاریخ ایران", "فرهنگ مردم"], ["تاریخ ایران", "فرهنگ مردم"]]})
    assert orch.process_document(info_for(xlsx)).lexicon.action == "learned"


# ---- JSON contract ------------------------------------------------------------------------
def _valid_doc(project, config, info_for):
    orch, _ = orchestrator(config)
    return to_json_dict(orch.process_document(info_for(make_text_pdf(project / "data" / "p.pdf", [FA_LONG]))))


def test_evaluated_block_shape_and_validation(project, config, info_for):
    data = _valid_doc(project, config, info_for)
    validate_output_dict(data)
    block = data["lexicon"]
    assert block["action"] == "evaluated"
    assert {"coverage", "tokens", "known_tokens", "dictionary_size", "reliable", "note", "unknown_sample",
            "foreign_letter_ratio"} <= set(block)
    json.dumps(data, ensure_ascii=False)  # serialisable


@pytest.mark.parametrize("bad", [{"action": "magic"}, {"action": "evaluated", "coverage": 1.5},
                                 {"action": "evaluated", "coverage": "high"}, "text"])
def test_invalid_lexicon_block_is_rejected(project, config, info_for, bad):
    data = _valid_doc(project, config, info_for)
    data["lexicon"] = bad
    with pytest.raises(SchemaError):
        validate_output_dict(data)


def test_documents_without_the_block_still_validate(project, config, info_for):
    data = _valid_doc(project, config, info_for)
    del data["lexicon"]
    validate_output_dict(data)


# ---- run order ----------------------------------------------------------------------------
def test_trusted_files_are_processed_first_whatever_their_name(project, config):
    config.lexicon.min_words = 0
    make_text_pdf(project / "data" / "a_first.pdf", [FA_LONG])  # alphabetically first, but measured
    make_docx(project / "data" / "z_last.docx", [FA_LONG])
    reporter = RecordingReporter()
    _, results = run_process(config, reporter, registry())
    order = [p["path"] for e, p in reporter.events if e == "document_start"]
    assert order == ["z_last.docx", "a_first.pdf"]
    by_path = {r.info.relative_path: r for r in results}
    assert by_path["z_last.docx"].lexicon.action == "learned"
    assert by_path["a_first.pdf"].lexicon.coverage == 1.0  # it saw the words learned from the docx


def test_order_is_untouched_when_the_lexicon_is_off(project, config):
    config.lexicon.enabled = False
    make_text_pdf(project / "data" / "a_first.pdf", [FA_LONG])
    make_docx(project / "data" / "z_last.docx", [FA_LONG])
    reporter = RecordingReporter()
    run_process(config, reporter, registry())
    assert [p["path"] for e, p in reporter.events if e == "document_start"] == ["a_first.pdf", "z_last.docx"]


def test_dictionary_grows_across_runs_and_files_are_not_counted_twice(project, config):
    make_docx(project / "data" / "a.docx", [FA_LONG])
    run_process(config, RecordingReporter(), registry())
    size_after_first = LexiconService.from_config(config).dictionary_size
    _, results = run_process(config, RecordingReporter(), registry())
    assert results[0].lexicon.action == "already_learned"
    assert LexiconService.from_config(config).dictionary_size == size_after_first


# ---- summary and terminal ---------------------------------------------------------------------
def test_percent_is_floored_and_never_rounds_up_to_100():
    assert format_percent(999, 1000) == "99.9%" and format_percent(1000, 1000) == "100%"
    assert format_percent(2, 3) == "66.6%" and format_percent(0, 0) == "n/a"


def test_summary_weights_coverage_by_words(project, config, info_for):
    big = LexiconReport("evaluated", 5000, tokens=900, known_tokens=900, coverage=1.0)
    small = LexiconReport("evaluated", 5200, tokens=100, known_tokens=0, coverage=0.0)
    learned = LexiconReport("learned", 5300, tokens=50, new_words=3)
    results = []
    for report in (big, small, learned):
        orch, _ = orchestrator(config, lexicon=False)
        r = orch.process_document(info_for(make_docx(project / "data" / f"{len(results)}.docx", [FA_LONG])))
        r.lexicon = report
        results.append(r)
    summary = build_summary(results, 1.0)
    assert (summary.lexicon_docs, summary.lexicon_tokens, summary.lexicon_known) == (2, 1000, 900)
    assert summary.lexicon_coverage == 0.9 and summary.lexicon_words == 5300
    text = format_summary(summary)
    assert "Lexicon coverage: 90% over 2 document(s) | dictionary: 5,300 words" in text


def test_summary_has_no_lexicon_line_when_nothing_was_measured():
    assert "Lexicon" not in format_summary(RunSummary())


def test_terminal_lines():
    ok = LexiconReport("evaluated", 12350, tokens=1240, known_tokens=1084, coverage=0.8742, reliable=True,
                       foreign_letter_ratio=0.0)
    assert format_lexicon(ok) == ["Lexicon coverage: 87.4% (1,084 of 1,240 words) | dictionary: 12,350 words"]
    noisy = LexiconReport("evaluated", 12350, tokens=100, known_tokens=20, coverage=0.2, reliable=False,
                          note="low reliability: x", foreign_letter_ratio=0.157)
    first, second = format_lexicon(noisy)
    assert first.endswith("| non-Persian letters: 15.7%") and second == "  note: low reliability: x"
    assert "none" not in format_lexicon(LexiconReport("evaluated", 5, coverage=None, note="no Persian words found in the text"))[0]
    assert "learned 3 new word(s)" in format_lexicon(LexiconReport("learned", 600, new_words=3))[0]
    assert "already learned" in format_lexicon(LexiconReport("already_learned", 600))[0]


# ---- CLI ----------------------------------------------------------------------------------
@pytest.fixture
def cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for var in ("GROQ_API_KEY", "OPENROUTER_API_KEY", "PARSEXTRACT_AI_ENABLED"):
        monkeypatch.delenv(var, raising=False)
    assert main(["init"]) == EXIT_OK
    return tmp_path


def test_cli_prints_learning_and_coverage(cwd, capsys):
    make_docx(cwd / "data" / "a.docx", [FA_LONG])
    make_text_pdf(cwd / "data" / "b.pdf", [FA_LONG])
    capsys.readouterr()
    assert main(["process"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "Lexicon: learned" in out and "Lexicon coverage:" in out and "over 1 document(s)" in out
    assert (cwd / "lexicon" / "lexicon.sqlite").is_file()
    doc = json.loads((cwd / "output" / "b.json").read_text(encoding="utf-8"))
    assert doc["lexicon"]["action"] == "evaluated" and "lexicon" in json.loads(
        (cwd / "output" / "a.json").read_text(encoding="utf-8"))


def test_cli_no_lexicon_flag(cwd, capsys):
    make_docx(cwd / "data" / "a.docx", [FA_LONG])
    capsys.readouterr()
    assert main(["process", "--no-lexicon"]) == EXIT_OK
    assert "Lexicon" not in capsys.readouterr().out
    assert not (cwd / "lexicon").exists()
    assert "lexicon" not in json.loads((cwd / "output" / "a.json").read_text(encoding="utf-8"))


def test_report_command_shows_the_lexicon_line(cwd, capsys):
    make_docx(cwd / "data" / "a.docx", [FA_LONG])
    make_text_pdf(cwd / "data" / "b.pdf", [FA_LONG])
    main(["process"])
    capsys.readouterr()
    assert main(["report"]) == EXIT_OK
    assert "Lexicon coverage:" in capsys.readouterr().out


def test_init_ignores_the_dictionary_and_writes_a_loadable_section(cwd):
    from parsextract.core.config import load_config

    assert "lexicon/*" in (cwd / ".gitignore").read_text().splitlines()
    cfg = load_config(cwd, environ={})
    assert cfg.lexicon.enabled and cfg.lexicon.min_count == 2 and cfg.lexicon.min_words == 2000
