"""`parsextract ai setup` wizard: scripted answers, no real terminal, no network."""

import os
import sys

import pytest

from fake_terminal import KEY, URL, FakeTerminal, answers
from parsextract.ai.base import HTTPFailure
from parsextract.ai.doctor import PROBE_TEXT
from parsextract.cli import ai_setup
from parsextract.core.ai_endpoints import parse_ai_endpoints, validate_ai_endpoints
from parsextract.core.config import load_config, load_dotenv
from parsextract.core.exceptions import ConfigError


def read_env(path):
    env: dict[str, str] = {}
    load_dotenv(path, env)
    return env


def run(tmp_path, *script, **kw):
    terminal = FakeTerminal(*script, **kw)
    result = ai_setup.run_ai_setup(terminal, tmp_path, environ={})
    return terminal, result


def no_secret_in_output(capsys, *secrets):
    captured = capsys.readouterr()
    for secret in secrets:
        assert secret not in captured.out and secret not in captured.err
    return captured


# -- successful setup ----------------------------------------------------------------------
def test_successful_setup_writes_the_existing_variables(tmp_path, capsys):
    terminal, result = run(tmp_path, *answers(style="1", name="my-groq"))
    assert result.saved and result.slot == 1
    env = read_env(tmp_path / ".env")
    assert env == {
        "AI_1_BASE_URL": URL,
        "AI_1_API_KEY": KEY,
        "AI_1_MODEL": "vision-1",
        "AI_1_STYLE": "openai",
        "AI_1_NAME": "my-groq",
    }
    out = no_secret_in_output(capsys, KEY).out
    assert "ParsExtract AI Setup" in out and "API Key: ********" in out and "Configuration saved successfully." in out
    # the key is requested through the hidden channel only
    assert len(terminal.secret_labels) == 1 and not any("Key" in label for label in terminal.plain_labels)


def test_the_result_is_accepted_by_the_existing_validation(tmp_path):
    run(tmp_path, *answers())
    config = load_config(tmp_path, environ={})
    validate_ai_endpoints(config.ai_endpoints, config.legacy_ai_variables)
    ep = config.ai_endpoints[0]
    assert (ep.base_url, ep.api_key, ep.model, ep.style, ep.name) == (URL, KEY, "vision-1", "openai", "ai1")


def test_provider_name_is_optional(tmp_path):
    run(tmp_path, *answers(name=""))
    assert "AI_1_NAME" not in read_env(tmp_path / ".env")


@pytest.mark.parametrize(("choice", "style"), [("", "openai"), ("1", "openai"), ("2", "gemini"), ("GEMINI", "gemini")])
def test_api_style_choices(tmp_path, choice, style):
    run(tmp_path, *answers(style=choice))
    assert read_env(tmp_path / ".env")["AI_1_STYLE"] == style


def test_invalid_style_is_asked_again(tmp_path, capsys):
    terminal = FakeTerminal(KEY, URL, "m", "9", "claude", "2", "", "y", "n")
    ai_setup.run_ai_setup(terminal, tmp_path, environ={})
    assert read_env(tmp_path / ".env")["AI_1_STYLE"] == "gemini"
    assert "choose a number" in capsys.readouterr().err


def test_empty_key_is_fine_for_a_local_server(tmp_path):
    run(tmp_path, *answers(key="", url="http://localhost:11434/v1"))
    env = read_env(tmp_path / ".env")
    assert env["AI_1_BASE_URL"] == "http://localhost:11434/v1" and "AI_1_API_KEY" not in env
    validate_ai_endpoints(load_config(tmp_path, environ={}).ai_endpoints)


def test_empty_key_for_a_remote_server_is_asked_again(tmp_path, capsys):
    terminal = FakeTerminal("", URL, KEY, "m", "", "", "y", "n")
    ai_setup.run_ai_setup(terminal, tmp_path, environ={})
    assert read_env(tmp_path / ".env")["AI_1_API_KEY"] == KEY
    assert "needs an API key" in capsys.readouterr().err


def test_key_with_spaces_is_rejected_without_echoing_it(tmp_path, capsys):
    terminal = FakeTerminal("Bearer sk-secret-xyz-123456", KEY, URL, "m", "", "", "y", "n")
    ai_setup.run_ai_setup(terminal, tmp_path, environ={})
    assert read_env(tmp_path / ".env")["AI_1_API_KEY"] == KEY
    no_secret_in_output(capsys, "sk-secret-xyz-123456", KEY)


@pytest.mark.parametrize("bad", ["http://api.example.com/v1", "ftp://x.example/v1", "https://user:pw@api.example.com/v1", "not a url", ""])
def test_invalid_base_url_is_asked_again_with_the_existing_rules(tmp_path, capsys, bad):
    terminal = FakeTerminal(KEY, bad, URL, "m", "", "", "y", "n")
    ai_setup.run_ai_setup(terminal, tmp_path, environ={})
    assert read_env(tmp_path / ".env")["AI_1_BASE_URL"] == URL
    err = capsys.readouterr().err
    assert "[ERROR]" in err and "pw@" not in err  # the message never repeats the URL


def test_arbitrary_model_names_are_accepted(tmp_path):
    run(tmp_path, *answers(model="meta-llama/llama-4:free"))
    assert read_env(tmp_path / ".env")["AI_1_MODEL"] == "meta-llama/llama-4:free"


def test_invalid_or_duplicate_provider_names_are_asked_again(tmp_path, capsys):
    (tmp_path / ".env").write_text(f"AI_1_BASE_URL={URL}\nAI_1_API_KEY=k\nAI_1_MODEL=m\nAI_1_NAME=main\n")
    terminal = FakeTerminal(KEY, "https://api.other.example/v1", "m2", "", "My Groq Endpoint", "main", "second", "y", "n")
    ai_setup.run_ai_setup(terminal, tmp_path, environ={})
    assert read_env(tmp_path / ".env")["AI_2_NAME"] == "second"
    err = capsys.readouterr().err
    assert "may only contain" in err and "already used" in err


# -- cancellation and non-interactive use -----------------------------------------------------
def test_declining_the_summary_changes_nothing(tmp_path, capsys):
    original = "# keep me\nOTHER=1\n"
    (tmp_path / ".env").write_text(original)
    _, result = run(tmp_path, *answers(save="n"))
    assert not result.saved and (tmp_path / ".env").read_text() == original
    assert "Cancelled" in capsys.readouterr().out


def test_declining_does_not_create_a_file(tmp_path):
    run(tmp_path, *answers(save="no"))
    assert not (tmp_path / ".env").exists()


@pytest.mark.parametrize("position", range(6))
def test_ctrl_c_at_any_prompt_writes_nothing(tmp_path, position):
    script = answers()[:position] + [KeyboardInterrupt]
    (tmp_path / ".env").write_text("OTHER=1\n")
    with pytest.raises(KeyboardInterrupt):
        run(tmp_path, *script)
    assert (tmp_path / ".env").read_text() == "OTHER=1\n"
    assert [p.name for p in tmp_path.iterdir()] == [".env"]


def test_end_of_input_writes_nothing(tmp_path):
    with pytest.raises(EOFError):
        run(tmp_path, KEY, URL)
    assert not (tmp_path / ".env").exists()


def test_non_interactive_stdin_is_a_clear_error_not_a_hang(tmp_path):
    with pytest.raises(ConfigError, match="needs a terminal") as info:
        run(tmp_path, interactive=False)
    assert ".env" in str(info.value) and not (tmp_path / ".env").exists()


def test_the_real_terminal_reports_non_interactive_stdin(monkeypatch):
    class NotATty:
        def isatty(self):
            return False

    monkeypatch.setattr(sys, "stdin", NotATty())
    assert ai_setup.Terminal().is_interactive() is False


# -- existing configuration -------------------------------------------------------------------
EXISTING = (
    "# ParsExtract\nTZ=UTC\n\n"
    "AI_1_BASE_URL=https://api.groq.com/openai/v1\nAI_1_API_KEY=gsk-first-0123456789\nAI_1_MODEL=first\n"
    "AI_1_NAME=groq\n"
    "# comment between\nOTHER_SECRET=keep-me\n"
)


def test_second_endpoint_goes_after_the_first_without_touching_it(tmp_path):
    (tmp_path / ".env").write_text(EXISTING)
    _, result = run(tmp_path, *answers())
    assert result.slot == 2
    assert (tmp_path / ".env").read_text().startswith(EXISTING)
    endpoints = parse_ai_endpoints(read_env(tmp_path / ".env"))
    assert [(e.slot, e.name) for e in endpoints] == [(1, "groq"), (2, "ai2")]  # fallback order unchanged


def test_unrelated_variables_and_comments_survive(tmp_path):
    (tmp_path / ".env").write_text(EXISTING)
    run(tmp_path, *answers())
    env = read_env(tmp_path / ".env")
    assert env["TZ"] == "UTC" and env["OTHER_SECRET"] == "keep-me"
    assert "# comment between\n" in (tmp_path / ".env").read_text()


def test_existing_endpoints_are_listed_without_their_keys(tmp_path, capsys):
    (tmp_path / ".env").write_text(EXISTING)
    run(tmp_path, *answers(save="n"))
    out = no_secret_in_output(capsys, "gsk-first-0123456789", KEY).out
    assert "1. groq  api.groq.com  first" in out and "fallback position 2" in out


def test_an_incomplete_slot_is_kept_and_the_new_endpoint_comes_after_it(tmp_path, capsys):
    original = "AI_1_BASE_URL=https://api.groq.com/openai/v1\nAI_1_MODEL=half-done\n"
    (tmp_path / ".env").write_text(original)
    _, result = run(tmp_path, *answers())
    assert result.slot == 2 and (tmp_path / ".env").read_text().startswith(original)
    assert "[incomplete: left unchanged]" in capsys.readouterr().out


def test_gaps_in_slot_numbers_are_not_reused(tmp_path):
    (tmp_path / ".env").write_text(f"AI_3_BASE_URL={URL}\nAI_3_API_KEY=k\nAI_3_MODEL=m\n")
    _, result = run(tmp_path, *answers(url="https://api.other.example/v1"))
    assert result.slot == 4


def test_the_template_from_init_is_filled_in_place(tmp_path):
    from parsextract.cli.commands import _ENV_TEMPLATE

    (tmp_path / ".env").write_text(_ENV_TEMPLATE)
    _, result = run(tmp_path, *answers())
    assert result.slot == 1
    text = (tmp_path / ".env").read_text()
    assert text.count("AI_1_BASE_URL=") == 1 and "AI_2_BASE_URL=\n" in text and "# AI_1_NAME=my-label" in text
    assert read_env(tmp_path / ".env")["AI_1_MODEL"] == "vision-1"


def test_a_variable_set_in_the_process_environment_counts_as_a_used_slot(tmp_path):
    env = {"AI_1_BASE_URL": URL, "AI_1_API_KEY": "k", "AI_1_MODEL": "m"}
    terminal = FakeTerminal(*answers(url="https://api.other.example/v1"))
    result = ai_setup.run_ai_setup(terminal, tmp_path, environ=env)
    assert result.slot == 2


def test_a_broken_existing_env_stops_before_asking_anything(tmp_path):
    (tmp_path / ".env").write_text("AI_1_BASEURL=oops\n")
    terminal = FakeTerminal(*answers())
    with pytest.raises(ConfigError, match="AI_1_BASEURL"):
        ai_setup.run_ai_setup(terminal, tmp_path, environ={})
    assert terminal.answers == answers()  # nothing was consumed


def test_the_same_url_and_model_is_noted_but_allowed(tmp_path, capsys):
    (tmp_path / ".env").write_text(f"AI_1_BASE_URL={URL}\nAI_1_API_KEY=k\nAI_1_MODEL=vision-1\n")
    run(tmp_path, *answers(name="again"))
    assert "slot 1 already uses the same Base URL and model" in capsys.readouterr().out


def test_a_write_failure_keeps_the_old_file_and_leaks_no_secret(tmp_path, monkeypatch, capsys):
    (tmp_path / ".env").write_text(EXISTING)

    def boom(src, dst):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(ConfigError, match="nothing was changed") as info:
        run(tmp_path, *answers())
    assert KEY not in str(info.value)
    assert (tmp_path / ".env").read_text() == EXISTING
    assert [p.name for p in tmp_path.iterdir()] == [".env"]


# -- connection test (uses the doctor's check; the network is mocked) ----------------------------
def mock_network(monkeypatch, reply):
    seen = []

    def fake(self, url, headers, payload, timeout):
        seen.append((self.name, url))
        if isinstance(reply, Exception):
            raise reply
        return {"choices": [{"message": {"content": reply}}]}

    monkeypatch.setattr("parsextract.ai.base.BaseAIProvider._post_json", fake)
    return seen


def test_connection_test_ok_checks_only_the_new_endpoint(tmp_path, monkeypatch, capsys):
    (tmp_path / ".env").write_text(EXISTING)
    seen = mock_network(monkeypatch, PROBE_TEXT)
    _, result = run(tmp_path, *answers(test="y"))
    assert result.tested and result.test_ok
    assert seen == [("ai2", "https://api.example.com/v1/chat/completions")]
    out = no_secret_in_output(capsys, KEY, "gsk-first").out
    assert "[OK]" in out and "synthetic test image" in out


@pytest.mark.parametrize(
    ("failure", "needle"),
    [(HTTPFailure(401, f"bad key {KEY}"), "AI_1_API_KEY"), (HTTPFailure(404, "no such model"), "AI_1_MODEL"), (TimeoutError(), "TimeoutError")],
)
def test_connection_failures_are_reported_clearly_and_the_config_stays_saved(tmp_path, monkeypatch, capsys, failure, needle):
    mock_network(monkeypatch, failure)
    monkeypatch.setattr("parsextract.ai.base.time.sleep", lambda s: None)
    _, result = run(tmp_path, *answers(test="y"))
    assert result.saved and result.tested and not result.test_ok
    assert read_env(tmp_path / ".env")["AI_1_API_KEY"] == KEY
    out = no_secret_in_output(capsys, KEY).out
    assert "[FAIL]" in out and needle in out and "was saved" in out


def test_a_model_that_ignores_the_image_is_a_warning(tmp_path, monkeypatch, capsys):
    mock_network(monkeypatch, "I cannot see an image")
    _, result = run(tmp_path, *answers(test="y"))
    assert result.test_ok and "[WARN]" in capsys.readouterr().out


def test_skipping_the_test_keeps_the_configuration_and_sends_nothing(tmp_path, monkeypatch):
    seen = mock_network(monkeypatch, PROBE_TEXT)
    _, result = run(tmp_path, *answers(test="n"))
    assert result.saved and not result.tested and seen == []
    assert (tmp_path / ".env").exists()


def test_ctrl_c_at_the_test_question_keeps_the_saved_configuration(tmp_path, capsys):
    terminal = FakeTerminal(*answers()[:-1], KeyboardInterrupt)
    result = ai_setup.run_ai_setup(terminal, tmp_path, environ={})
    assert result.saved and read_env(tmp_path / ".env")["AI_1_MODEL"] == "vision-1"
    assert "was saved" in capsys.readouterr().out


def test_a_crash_inside_the_test_does_not_lose_the_configuration(tmp_path, monkeypatch, capsys):
    mock_network(monkeypatch, ConnectionResetError("boom " + KEY))
    _, result = run(tmp_path, *answers(test="y"))
    assert result.saved and not result.test_ok
    no_secret_in_output(capsys, KEY)
