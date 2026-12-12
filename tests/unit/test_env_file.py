"""`.env` editing for `parsextract ai setup`: minimal edits, no overwrite, atomic and safe writes."""

import os
import sys

import pytest

from parsextract.core.ai_endpoints import AIEndpoint, parse_ai_endpoints
from parsextract.core.config import load_dotenv
from parsextract.core.env_file import (
    EnvText,
    add_endpoint_lines,
    choose_slot,
    format_env_value,
    read_env_text,
    slots_mentioned,
    verify_saved_endpoint,
    write_env_atomic,
)
from parsextract.core.exceptions import ConfigError

TEMPLATE = (
    "# AI fallback (used only with --ai).\n"
    "AI_1_BASE_URL=\n"
    "AI_1_API_KEY=\n"
    "AI_1_MODEL=\n"
    "# AI_1_STYLE=openai    # openai (default) | gemini\n"
    "# AI_1_NAME=my-label   # optional label shown in logs (default: ai1)\n"
    "\n"
    "AI_2_BASE_URL=\n"
    "AI_2_API_KEY=\n"
    "AI_2_MODEL=\n"
)

NEW = {"BASE_URL": "https://api.new.example/v1", "API_KEY": "sk-new-0123456789", "MODEL": "m/new:1", "STYLE": "openai", "NAME": ""}


def ep(slot, **kw):
    values = {"base_url": f"https://api{slot}.example/v1", "api_key": f"key{slot}", "model": f"m{slot}", "name": f"ai{slot}"}
    values.update(kw)
    return AIEndpoint(slot=slot, **values)


def endpoints_of(text: EnvText, tmp_path):
    """Read the document back with the project's own `.env` reader."""
    path = tmp_path / "read-back.env"
    path.write_bytes(text.to_bytes())
    env: dict[str, str] = {}
    load_dotenv(path, env)
    return parse_ai_endpoints(env)


# -- values --------------------------------------------------------------------------------
@pytest.mark.parametrize("value", ["sk-abc123", "a/b:c", "my model", "has # hash", "it's", 'say "hi"', "=starts-with-equals"])
def test_values_round_trip_through_the_real_reader(tmp_path, value):
    path = tmp_path / ".env"
    path.write_text(f"AI_1_MODEL={format_env_value(value)}\n", encoding="utf-8")
    env: dict[str, str] = {}
    load_dotenv(path, env)
    assert env["AI_1_MODEL"] == value


@pytest.mark.parametrize("value", ["", "a\nb", "a\x00b", "both ' and \""])
def test_values_that_cannot_be_written_safely_are_refused(value):
    with pytest.raises(ConfigError):
        format_env_value(value)


# -- slot choice ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("used", "mentioned", "expected"),
    [
        ([], [], 1),
        ([1], [1], 2),
        ([1, 3], [1, 3], 4),  # gaps are not reused: that would change the priority
        ([], [1, 2], 1),  # empty template placeholders are reused
        ([1], [1, 2], 2),
        ([3], [1, 2, 3], 4),  # a placeholder before an existing slot would jump the queue
    ],
)
def test_choose_slot_never_goes_before_an_existing_endpoint(used, mentioned, expected):
    assert choose_slot([ep(n) for n in used], mentioned) == expected


def test_slots_mentioned_ignores_comments():
    text = EnvText.from_bytes(TEMPLATE.encode())
    assert slots_mentioned(text) == {1, 2}


# -- editing -------------------------------------------------------------------------------
def test_new_file_gets_a_block():
    out = add_endpoint_lines(EnvText(lines=[]), 1, NEW)
    assert "".join(out.lines) == (
        "AI_1_BASE_URL=https://api.new.example/v1\nAI_1_API_KEY=sk-new-0123456789\nAI_1_MODEL=m/new:1\nAI_1_STYLE=openai\n"
    )


def test_existing_content_is_kept_byte_for_byte_and_the_block_is_appended(tmp_path):
    original = "# my notes\nOTHER=1\n\nexport AI_1_BASE_URL=https://a.example/v1  # first\nAI_1_API_KEY=k\nAI_1_MODEL=m\nTZ=UTC"
    out = add_endpoint_lines(EnvText.from_bytes(original.encode()), 2, NEW)
    text = "".join(out.lines)
    assert text.startswith(original + "\n\nAI_2_BASE_URL=")  # missing final newline repaired, blank separator added
    assert [e.slot for e in endpoints_of(out, tmp_path)] == [1, 2]


def test_crlf_and_bom_are_preserved():
    raw = b"\xef\xbb\xbfOTHER=1\r\nAI_1_BASE_URL=https://a.example/v1\r\nAI_1_API_KEY=k\r\nAI_1_MODEL=m\r\n"
    out = add_endpoint_lines(EnvText.from_bytes(raw), 2, NEW)
    data = out.to_bytes()
    assert data.startswith(b"\xef\xbb\xbfOTHER=1\r\n") and data.startswith(raw)
    assert b"\n" not in data.replace(b"\r\n", b"")


def test_template_placeholders_are_filled_in_place():
    out = add_endpoint_lines(EnvText.from_bytes(TEMPLATE.encode()), 1, {**NEW, "NAME": "my-groq"})
    lines = "".join(out.lines).splitlines()
    assert lines[1:3] == ["AI_1_BASE_URL=https://api.new.example/v1", "AI_1_API_KEY=sk-new-0123456789"]
    assert lines[3:5] == ["AI_1_MODEL=m/new:1", "AI_1_STYLE=openai"]  # added right after the slot's last line
    assert "# AI_1_STYLE=openai    # openai (default) | gemini" in lines  # template comments stay
    assert lines[-3:] == ["AI_2_BASE_URL=", "AI_2_API_KEY=", "AI_2_MODEL="]  # slot 2 untouched
    assert "AI_1_NAME=my-groq" in lines


def test_a_local_endpoint_without_key_writes_no_key_line():
    out = add_endpoint_lines(EnvText(lines=[]), 1, {**NEW, "BASE_URL": "http://localhost:11434/v1", "API_KEY": ""})
    assert "API_KEY" not in "".join(out.lines)


def test_an_existing_value_is_never_overwritten():
    text = EnvText.from_bytes(b"AI_1_BASE_URL=https://a.example/v1\n")
    with pytest.raises(ConfigError, match="refusing to overwrite"):
        add_endpoint_lines(text, 1, NEW)


def test_duplicate_lines_keep_the_first_active_one_working(tmp_path):
    # Duplicate keys: the reader keeps the first non-empty value. We fill the first (empty) line only.
    text = EnvText.from_bytes(b"AI_1_MODEL=\nAI_1_MODEL=\n")
    out = add_endpoint_lines(text, 1, NEW)
    assert [e.model for e in endpoints_of(out, tmp_path)] == ["m/new:1"]


# -- reading and writing files ------------------------------------------------------------
def test_missing_file_reads_as_empty(tmp_path):
    assert read_env_text(tmp_path / ".env").lines == []


def test_invalid_utf8_is_a_clear_error(tmp_path):
    (tmp_path / ".env").write_bytes(b"A=\xff\xfe\n")
    with pytest.raises(ConfigError, match="UTF-8"):
        read_env_text(tmp_path / ".env")


def test_write_creates_the_file_without_leftovers(tmp_path):
    write_env_atomic(tmp_path / ".env", b"A=1\n")
    assert (tmp_path / ".env").read_bytes() == b"A=1\n"
    assert [p.name for p in tmp_path.iterdir()] == [".env"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_new_file_is_owner_only(tmp_path):
    (tmp_path / ".env").write_text("A=1\n")
    os.chmod(tmp_path / ".env", 0o644)
    write_env_atomic(tmp_path / ".env", b"A=2\n")
    assert (tmp_path / ".env").stat().st_mode & 0o777 == 0o600


def test_failed_verification_keeps_the_old_file_and_removes_the_temp_file(tmp_path):
    (tmp_path / ".env").write_bytes(b"OLD=1\n")

    def refuse(_path):
        raise ConfigError("no")

    with pytest.raises(ConfigError):
        write_env_atomic(tmp_path / ".env", b"NEW=1\n", refuse)
    assert (tmp_path / ".env").read_bytes() == b"OLD=1\n"
    assert [p.name for p in tmp_path.iterdir()] == [".env"]


def test_failed_replace_keeps_the_old_file_and_hides_details(tmp_path, monkeypatch):
    (tmp_path / ".env").write_bytes(b"OLD=1\n")

    def boom(src, dst):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(ConfigError, match="nothing was changed") as info:
        write_env_atomic(tmp_path / ".env", b"SECRET=sk-abcdefghijkl\n")
    assert "sk-abc" not in str(info.value)
    assert (tmp_path / ".env").read_bytes() == b"OLD=1\n"
    assert [p.name for p in tmp_path.iterdir()] == [".env"]


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_a_symlinked_env_is_written_through(tmp_path):
    real = tmp_path / "real.env"
    real.write_bytes(b"A=1\n")
    (tmp_path / ".env").symlink_to(real)
    write_env_atomic(tmp_path / ".env", b"A=2\n")
    assert (tmp_path / ".env").is_symlink() and real.read_bytes() == b"A=2\n"


def test_verify_rejects_a_file_that_changes_an_existing_endpoint(tmp_path):
    before = [ep(1)]
    new = ep(2)
    bad = tmp_path / "bad.env"
    bad.write_text("AI_1_BASE_URL=https://other.example/v1\nAI_1_API_KEY=key1\nAI_1_MODEL=m1\n")
    with pytest.raises(ConfigError, match="existing AI endpoint"):
        verify_saved_endpoint(before, new)(bad)
    missing = tmp_path / "missing.env"
    missing.write_text("AI_1_BASE_URL=https://api1.example/v1\nAI_1_API_KEY=key1\nAI_1_MODEL=m1\n")
    with pytest.raises(ConfigError, match="new endpoint"):
        verify_saved_endpoint(before, new)(missing)
