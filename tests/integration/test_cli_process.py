import json
from pathlib import Path

import pytest

from helpers import FA_LONG, make_scanned_pdf
from parsextract.cli.commands import EXIT_FAILED_DOCS, EXIT_OK, EXIT_USAGE, main


@pytest.fixture
def cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # keep real keys / user env out of CLI tests
    for var in ("GROQ_API_KEY", "OPENROUTER_API_KEY", "PARSEXTRACT_AI_ENABLED"):
        monkeypatch.delenv(var, raising=False)
    return tmp_path


def test_init_creates_structure_and_is_idempotent(cwd, capsys):
    assert main(["init"]) == EXIT_OK
    for rel in ("data", "output", "logs", "config/parsextract.toml", ".env.example"):
        assert (cwd / rel).exists()
    gitignore = (cwd / ".gitignore").read_text()
    assert ".env" in gitignore.splitlines()
    first = capsys.readouterr().out
    assert "Created" in first
    assert main(["init"]) == EXIT_OK
    assert "Nothing to do" in capsys.readouterr().out
    assert (cwd / ".gitignore").read_text().count(".env") == gitignore.count(".env")


def test_init_preserves_existing_gitignore_content(cwd):
    (cwd / ".gitignore").write_text("node_modules/\n")
    main(["init"])
    text = (cwd / ".gitignore").read_text()
    assert text.startswith("node_modules/") and ".env" in text


def test_generated_config_is_loadable(cwd):
    from parsextract.core.config import load_config

    main(["init"])
    cfg = load_config(cwd, environ={})
    assert cfg.ai.enabled is False and cfg.paths.data_dir == "data"


def test_process_success_exit_code_and_output(cwd, capsys):
    main(["init"])
    (cwd / "data" / "a.txt").write_text(FA_LONG, encoding="utf-8")
    capsys.readouterr()
    assert main(["process"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "Found 1 supported documents." in out and "[1/1] a.txt" in out
    assert "Strategy: Direct text read" in out and "Validation: PASSED" in out
    assert "PROCESSING SUMMARY" in out and "Success rate: 100%" in out
    assert json.loads((cwd / "output" / "a.json").read_text(encoding="utf-8"))["status"] == "success"
    assert list((cwd / "logs").glob("run-*.jsonl"))


def test_process_failure_gives_exit_code_1_and_reason(cwd, capsys):
    main(["init"])
    (cwd / "data" / "bad.pdf").write_bytes(b"broken")
    (cwd / "data" / "good.txt").write_text(FA_LONG, encoding="utf-8")
    capsys.readouterr()
    assert main(["process"]) == EXIT_FAILED_DOCS
    out = capsys.readouterr().out
    assert "signature does not match" in out and "Success rate: 50%" in out
    assert (cwd / "output" / "good.json").exists()


def test_process_without_data_dir_is_a_usage_error(cwd, capsys):
    assert main(["process"]) == EXIT_USAGE
    assert "input directory not found" in capsys.readouterr().err


def test_process_bad_config_is_a_usage_error(cwd, capsys):
    main(["init"])
    (cwd / "config" / "parsextract.toml").write_text("[ai]\nnonsense = 1\n")
    assert main(["process"]) == EXIT_USAGE
    assert "unknown option" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("toml", "needle"),
    [
        ('[ocr]\nproviders = ["tessract"]\n', "ocr.providers: tessract"),
        ('[ai]\nproviders = ["groq", "gemin"]\n', "ai.providers: gemin"),
    ],
)
def test_misspelt_provider_name_is_a_usage_error(cwd, capsys, toml, needle):
    main(["init"])
    (cwd / "config" / "parsextract.toml").write_text(toml)
    assert main(["process"]) == EXIT_USAGE
    err = capsys.readouterr().err
    assert "unknown provider" in err and needle in err and "available:" in err


def test_cli_paths_override_config(cwd):
    main(["init"])
    (cwd / "inbox").mkdir()
    (cwd / "inbox" / "a.txt").write_text(FA_LONG, encoding="utf-8")
    assert main(["process", "--data-dir", "inbox", "--output-dir", "results"]) == EXIT_OK
    assert (cwd / "results" / "a.json").exists()


def test_no_ai_flag_overrides_enabled_config(cwd, capsys):
    main(["init"])
    (cwd / "config" / "parsextract.toml").write_text("[ai]\nenabled = true\n")
    make_scanned_pdf(cwd / "data" / "s.pdf")
    capsys.readouterr()
    main(["process", "--no-ai"])
    out = capsys.readouterr().out
    assert "AI fallback is ENABLED" not in out and "Skipped AI fallback" in out


def test_ai_flag_prints_privacy_warning(cwd, capsys):
    main(["init"])
    (cwd / "data" / "a.txt").write_text(FA_LONG, encoding="utf-8")
    capsys.readouterr()
    main(["process", "--ai"])
    assert "AI fallback is ENABLED" in capsys.readouterr().out


def test_ai_flags_are_mutually_exclusive(cwd):
    with pytest.raises(SystemExit) as exc:
        main(["process", "--ai", "--no-ai"])
    assert exc.value.code == 2


@pytest.mark.parametrize("other", ["--no-ai", "--ai"])
def test_ai_only_cannot_be_combined_with_other_ai_flags(cwd, other):
    # `--ai-only --no-ai` used to parse fine and silently ENABLE external AI calls.
    with pytest.raises(SystemExit) as exc:
        main(["process", "--ai-only", other])
    assert exc.value.code == 2


def test_ai_only_flag_prints_privacy_warning(cwd, capsys):
    main(["init"])
    (cwd / "data" / "a.txt").write_text(FA_LONG, encoding="utf-8")
    capsys.readouterr()
    main(["process", "--ai-only"])
    out = capsys.readouterr().out
    assert "AI fallback is ENABLED" in out




def test_spacing_flag_overrides_config(cwd, capsys):
    main(["init"])
    original = "این یک متن آزمایشی است که می شود خواند." * 2
    (cwd / "data" / "a.txt").write_text(original, encoding="utf-8")
    capsys.readouterr()
    assert main(["process", "--spacing", "rules"]) == EXIT_OK
    rules = json.loads((cwd / "output" / "a.json").read_text(encoding="utf-8"))
    assert "می\u200cشود" in rules["content"]["pages"][0]["text"]
    assert rules["content"]["pages"][0]["text_raw"] == original

    assert main(["process", "--spacing", "off"]) == EXIT_OK
    raw = json.loads((cwd / "output" / "a.json").read_text(encoding="utf-8"))
    assert "می شود" in raw["content"]["pages"][0]["text"]
    assert raw["content"]["pages"][0]["text_raw"] == raw["content"]["pages"][0]["text"]


def test_verbose_shows_check_details(cwd, capsys):
    main(["init"])
    (cwd / "data" / "a.txt").write_text(FA_LONG, encoding="utf-8")
    capsys.readouterr()
    main(["process", "--verbose"])
    out = capsys.readouterr().out
    assert "[DEBUG] check empty_output" in out


def test_report_shows_last_run(cwd, capsys):
    main(["init"])
    (cwd / "data" / "bad.pdf").write_bytes(b"broken")
    (cwd / "data" / "good.txt").write_text(FA_LONG, encoding="utf-8")
    main(["process"])
    capsys.readouterr()
    assert main(["report"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "PROCESSING SUMMARY" in out and "Files that need attention" in out and "bad.pdf" in out


def test_report_without_previous_run(cwd, capsys):
    main(["init"])
    assert main(["report"]) == EXIT_USAGE
    assert "no previous run" in capsys.readouterr().err


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0 and "parsextract 0.1.0" in capsys.readouterr().out


def test_persian_file_names_work(cwd, capsys):
    main(["init"])
    (cwd / "data" / "قرارداد.txt").write_text(FA_LONG, encoding="utf-8")
    capsys.readouterr()
    assert main(["process"]) == EXIT_OK
    assert (cwd / "output" / "قرارداد.json").exists()
    assert "قرارداد.txt" in capsys.readouterr().out
