"""`process --bina` and the `bina` command group. The model is never downloaded: the hub is faked."""

import os
import re
import sys
import types
from pathlib import Path

import pytest

from helpers import FA_LONG
from parsextract.cli.commands import EXIT_FAILED_DOCS, EXIT_OK, EXIT_USAGE, main
from parsextract.ocr import bina_model


@pytest.fixture
def cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for var in list(os.environ):
        if var in ("PARSEXTRACT_AI_ENABLED", "PARSEXTRACT_BINA_DIR") or re.match(r"AI_\d+_", var):
            monkeypatch.delenv(var, raising=False)
    return tmp_path


def fake_model(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    for name in bina_model.CODE_FILES + bina_model.DETECTOR_FILES + ("reader.onnx",):
        (path / name).write_bytes(b"x")


def prepare(cwd):
    main(["init"])
    (cwd / "data" / "a.txt").write_text(FA_LONG, encoding="utf-8")


def test_process_without_the_flag_never_mentions_bina(cwd, capsys):
    prepare(cwd)
    capsys.readouterr()
    assert main(["process"]) == EXIT_OK
    assert "Bina" not in capsys.readouterr().out


def test_process_bina_warns_about_the_licence_and_missing_model_then_continues(cwd, capsys):
    prepare(cwd)
    capsys.readouterr()
    assert main(["process", "--bina"]) == EXIT_OK  # a text file needs no OCR; the run is not blocked
    out = capsys.readouterr().out
    assert "NON-COMMERCIAL" in out
    assert "Bina is not available" in out and "using Tesseract instead" in out


def test_process_bina_with_a_ready_model_has_no_unavailable_warning(cwd, capsys, monkeypatch):
    prepare(cwd)
    fake_model(cwd / "models" / "bina")
    monkeypatch.setattr(bina_model, "missing_python_packages", lambda: [])
    capsys.readouterr()
    assert main(["process", "--bina"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "NON-COMMERCIAL" in out and "Bina is not available" not in out


def test_bina_and_ai_only_are_incompatible(cwd, capsys):
    prepare(cwd)
    assert main(["process", "--bina", "--ai-only"]) == EXIT_USAGE
    assert "--ai-only" in capsys.readouterr().err + ""


def test_bina_check_reports_a_missing_model(cwd, capsys):
    assert main(["bina", "check"]) == EXIT_FAILED_DOCS
    out = capsys.readouterr().out
    assert "[FAIL]" in out and "falls back to Tesseract" in out and "NON-COMMERCIAL" in out


def test_bina_check_reports_ready(cwd, capsys, monkeypatch):
    fake_model(cwd / "models" / "bina")
    monkeypatch.setattr(bina_model, "missing_python_packages", lambda: [])
    assert main(["bina", "check"]) == EXIT_OK
    assert "[OK]" in capsys.readouterr().out


def test_bina_check_honours_the_configured_folder(cwd, capsys, monkeypatch):
    fake_model(cwd / "weights")
    monkeypatch.setattr(bina_model, "missing_python_packages", lambda: [])
    monkeypatch.setenv("PARSEXTRACT_BINA_DIR", "weights")
    assert main(["bina", "check"]) == EXIT_OK


def test_download_requires_the_licence_confirmation(cwd, capsys, monkeypatch):
    called = []
    monkeypatch.setattr(bina_model, "download_model", lambda *a, **k: called.append(1))
    assert main(["bina", "download"]) == EXIT_USAGE
    captured = capsys.readouterr()
    assert "NON-COMMERCIAL" in captured.out and "--accept-license" in captured.err
    assert called == []


def test_download_with_confirmation_fetches_the_pinned_model(cwd, capsys, monkeypatch):
    seen = {}

    def fake_snapshot(**kwargs):
        seen.update(kwargs)
        fake_model(Path(kwargs["local_dir"]))
        (Path(kwargs["local_dir"]) / "reader.int8.onnx").write_bytes(b"x")

    monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(snapshot_download=fake_snapshot))
    assert main(["bina", "download", "--accept-license"]) == EXIT_OK
    assert seen["revision"] == bina_model.BINA_REVISION
    assert Path(seen["local_dir"]) == cwd / "models" / "bina"
    assert "process --bina" in capsys.readouterr().out


def test_download_to_a_custom_folder(cwd, monkeypatch):
    seen = {}

    def fake_snapshot(**kwargs):
        seen.update(kwargs)
        fake_model(Path(kwargs["local_dir"]))
        (Path(kwargs["local_dir"]) / "reader.int8.onnx").write_bytes(b"x")

    monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(snapshot_download=fake_snapshot))
    assert main(["bina", "download", "--accept-license", "--dir", "elsewhere"]) == EXIT_OK
    assert Path(seen["local_dir"]) == cwd / "elsewhere"


def test_download_failure_is_exit_1_with_a_message(cwd, capsys, monkeypatch):
    def boom(**kwargs):
        raise OSError("offline")

    monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(snapshot_download=boom))
    assert main(["bina", "download", "--accept-license"]) == EXIT_FAILED_DOCS
    assert "could not download" in capsys.readouterr().err


def test_bina_requires_a_subcommand(cwd):
    with pytest.raises(SystemExit) as exc:
        main(["bina"])
    assert exc.value.code == 2
