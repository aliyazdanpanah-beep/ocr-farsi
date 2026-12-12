"""`parsextract ai setup` through the real CLI entry point, plus backward compatibility of .env files."""

import os
import re

import pytest

from parsextract.ai.doctor import PROBE_TEXT
from parsextract.cli import ai_setup
from parsextract.cli.commands import EXIT_FAILED_DOCS, EXIT_INTERRUPTED, EXIT_OK, EXIT_USAGE, main
from parsextract.core.ai_endpoints import validate_ai_endpoints
from parsextract.core.config import load_config
from fake_terminal import KEY, FakeTerminal, answers

MANUAL_ENV = (
    "# written by hand\n"
    "AI_1_BASE_URL=https://api.example.com/v1\nAI_1_API_KEY=sk-manual-123456789012\nAI_1_MODEL=vision-1\n"
    "AI_1_STYLE=openai\nAI_1_NAME=manual\n"
    "AI_2_BASE_URL=http://localhost:11434/v1\nAI_2_MODEL=llava\n"
)


@pytest.fixture
def cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for key in list(os.environ):
        if re.match(r"AI_\d+_|(GROQ|OPENAI|GEMINI|OPENROUTER)_", key):
            monkeypatch.delenv(key)
    return tmp_path


def script(monkeypatch, *answers_, **kw):
    terminal = FakeTerminal(*answers_, **kw)
    monkeypatch.setattr(ai_setup, "Terminal", lambda: terminal)
    return terminal


def mock_network(monkeypatch, reply=PROBE_TEXT):
    seen = []

    def fake(self, url, headers, payload, timeout):
        seen.append(self.name)
        return {"choices": [{"message": {"content": reply}}]}

    monkeypatch.setattr("parsextract.ai.base.BaseAIProvider._post_json", fake)
    return seen


# -- the command itself --------------------------------------------------------------------
def test_ai_setup_saves_and_exits_ok(cwd, monkeypatch, capsys):
    script(monkeypatch, *answers())
    assert main(["ai", "setup"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "Configuration saved successfully." in out and KEY not in out
    assert "AI_1_MODEL=vision-1" in (cwd / ".env").read_text()


def test_ai_setup_with_a_passing_test_exits_ok(cwd, monkeypatch, capsys):
    script(monkeypatch, *answers(test="y"))
    mock_network(monkeypatch)
    assert main(["ai", "setup"]) == EXIT_OK
    assert "[OK]" in capsys.readouterr().out


def test_a_failing_test_exits_1_but_keeps_the_configuration(cwd, monkeypatch):
    script(monkeypatch, *answers(test="y"))
    mock_network(monkeypatch, reply="")  # model ignores images -> warn, not fail
    assert main(["ai", "setup"]) == EXIT_OK

    from parsextract.ai.base import HTTPFailure

    def deny(self, url, headers, payload, timeout):
        raise HTTPFailure(401, "no")

    monkeypatch.setattr("parsextract.ai.base.BaseAIProvider._post_json", deny)
    script(monkeypatch, *answers(url="https://api.second.example/v1", test="y"))
    assert main(["ai", "setup"]) == EXIT_FAILED_DOCS
    assert "AI_2_BASE_URL=https://api.second.example/v1" in (cwd / ".env").read_text()


def test_ctrl_c_exits_130_and_leaves_env_untouched(cwd, monkeypatch, capsys):
    (cwd / ".env").write_text(MANUAL_ENV)
    script(monkeypatch, KEY, KeyboardInterrupt)
    assert main(["ai", "setup"]) == EXIT_INTERRUPTED
    assert (cwd / ".env").read_text() == MANUAL_ENV
    assert "Cancelled" in capsys.readouterr().out


def test_declining_exits_ok_and_leaves_env_untouched(cwd, monkeypatch):
    (cwd / ".env").write_text(MANUAL_ENV)
    script(monkeypatch, *answers(save="n"))
    assert main(["ai", "setup"]) == EXIT_OK
    assert (cwd / ".env").read_text() == MANUAL_ENV


def test_without_a_terminal_it_fails_fast_instead_of_hanging(cwd, capsys):
    # pytest's stdin is not a terminal, so the real Terminal is used here
    assert main(["ai", "setup"]) == EXIT_USAGE
    assert "needs a terminal" in capsys.readouterr().err
    assert not (cwd / ".env").exists()


def test_a_broken_env_is_a_usage_error(cwd, monkeypatch, capsys):
    (cwd / ".env").write_text("AI_1_BASEURL=x\n")
    script(monkeypatch, *answers())
    assert main(["ai", "setup"]) == EXIT_USAGE
    assert "AI_1_BASEURL" in capsys.readouterr().err


# -- help and existing commands ------------------------------------------------------------------
def test_help_lists_the_new_group_and_every_old_command(capsys):
    with pytest.raises(SystemExit) as info:
        main(["--help"])
    assert info.value.code == 0
    out = capsys.readouterr().out
    for name in ("init", "process", "doctor", "bina", "ai", "report"):
        assert name in out
    with pytest.raises(SystemExit):
        main(["ai", "setup", "--help"])
    assert "interactive" in capsys.readouterr().out.lower()


def test_ai_without_a_subcommand_is_a_usage_error():
    with pytest.raises(SystemExit) as info:
        main(["ai"])
    assert info.value.code == 2


# -- backward compatibility ------------------------------------------------------------------------
def test_a_hand_written_env_works_without_ever_running_the_wizard(cwd, monkeypatch, capsys):
    (cwd / ".env").write_text(MANUAL_ENV)
    mock_network(monkeypatch)
    assert main(["doctor"]) == EXIT_OK
    out = capsys.readouterr().out
    assert out.count("[OK]") == 2 and "sk-manual" not in out
    config = load_config(cwd)
    assert [(e.slot, e.name) for e in config.ai_endpoints] == [(1, "manual"), (2, "ai2")]


def test_doctor_checks_the_wizard_endpoint_after_the_manual_ones(cwd, monkeypatch, capsys):
    (cwd / ".env").write_text(MANUAL_ENV)
    script(monkeypatch, *answers(url="https://api.third.example/v1", name="third"))
    assert main(["ai", "setup"]) == EXIT_OK
    assert (cwd / ".env").read_text().startswith(MANUAL_ENV)  # the manual part is untouched
    seen = mock_network(monkeypatch)
    assert main(["doctor"]) == EXIT_OK
    assert seen == ["manual", "ai2", "third"]  # fallback order = slot order
    config = load_config(cwd)
    validate_ai_endpoints(config.ai_endpoints, config.legacy_ai_variables)


def test_process_still_reads_the_endpoints_the_wizard_wrote(cwd, monkeypatch):
    assert main(["init"]) == EXIT_OK
    script(monkeypatch, *answers())
    assert main(["ai", "setup"]) == EXIT_OK
    (cwd / "data" / "note.txt").write_text("سلام دنیا، این یک متن آزمایشی است برای بررسی خط لوله.", encoding="utf-8")
    seen = mock_network(monkeypatch)
    assert main(["process", "--ai"]) == EXIT_OK  # a text file needs no AI: the pipeline just starts with the new slot
    assert seen == []


def test_init_then_setup_does_not_leak_the_key_into_tracked_files(cwd, monkeypatch):
    main(["init"])
    script(monkeypatch, *answers())
    main(["ai", "setup"])
    assert ".env" in (cwd / ".gitignore").read_text().splitlines()
    assert KEY not in (cwd / ".env.example").read_text() and KEY not in (cwd / "config" / "parsextract.toml").read_text()
