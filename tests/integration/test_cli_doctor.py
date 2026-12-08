import re

import pytest

from parsextract.ai.base import HTTPFailure
from parsextract.ai.doctor import PROBE_TEXT
from parsextract.cli.commands import EXIT_FAILED_DOCS, EXIT_OK, EXIT_USAGE, main

ENV = "AI_1_BASE_URL=https://api.example.com/v1\nAI_1_API_KEY=sk-secret-123456789012\nAI_1_MODEL=vision-1\n"


@pytest.fixture
def cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    import os

    for key in list(os.environ):
        if re.match(r"AI_\d+_|(GROQ|OPENAI|GEMINI|OPENROUTER)_", key):
            monkeypatch.delenv(key)
    return tmp_path


def reply_with(monkeypatch, result):
    def fake(self, url, headers, payload, timeout):
        if isinstance(result, Exception):
            raise result
        return {"choices": [{"message": {"content": result}}]}

    monkeypatch.setattr("parsextract.ai.base.BaseAIProvider._post_json", fake)


def test_doctor_reports_ok(cwd, capsys, monkeypatch):
    (cwd / ".env").write_text(ENV)
    reply_with(monkeypatch, PROBE_TEXT)
    assert main(["doctor"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "[OK]" in out and "api.example.com" in out and "vision-1" in out
    assert "Persian quality is not measured" in out and "sk-secret" not in out


def test_doctor_failure_exit_code_and_hint(cwd, capsys, monkeypatch):
    (cwd / ".env").write_text(ENV)
    reply_with(monkeypatch, HTTPFailure(404, "model not found"))
    assert main(["doctor"]) == EXIT_FAILED_DOCS
    out = capsys.readouterr().out
    assert "[FAIL]" in out and "AI_1_MODEL" in out


def test_doctor_without_endpoints_is_a_usage_error(cwd, capsys):
    assert main(["doctor"]) == EXIT_USAGE
    assert "no AI endpoint is configured" in capsys.readouterr().err


def test_doctor_with_a_broken_slot_names_the_variable(cwd, capsys):
    (cwd / ".env").write_text("AI_1_BASE_URL=https://api.example.com/v1\nAI_1_MODEL=m\n")
    assert main(["doctor"]) == EXIT_USAGE
    assert "AI_1_API_KEY" in capsys.readouterr().err
