"""Small, careful editor for the AI_<n>_* slots in a `.env` file.

Used by `parsextract ai setup`. It only knows the file *format*; what an endpoint means and
whether it is valid stays in `core/ai_endpoints.py` and `core/security.py`.

Guarantees:
- every line that is not part of the new endpoint is kept byte for byte (comments, unrelated
  variables, other slots, line endings, a BOM, a missing final newline);
- an existing slot is never overwritten: a new endpoint goes into a free slot after the last one,
  so the fallback order of the existing endpoints does not change;
- the file is replaced atomically (temp file in the same folder + `os.replace`), restricted to
  the owner where the OS supports it, and checked with the real `.env` reader before it replaces
  the old one;
- error messages never contain a value from the file.
"""

from __future__ import annotations

import codecs
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Mapping, Optional

from parsextract.core.ai_endpoints import AIEndpoint, parse_ai_endpoints
from parsextract.core.config import load_dotenv
from parsextract.core.exceptions import ConfigError

# Order in which the variables of a new slot are written.
_SUFFIX_ORDER = ("BASE_URL", "API_KEY", "MODEL", "STYLE", "NAME")

# `AI_2_MODEL=...`, `export AI_2_MODEL = ...` (a commented line does not match).
_SLOT_LINE = re.compile(r"^(?P<prefix>\s*(?:export\s+)?)AI_(?P<slot>\d+)_(?P<suffix>[A-Z_]+)(?P<eq>\s*=\s*)(?P<value>.*)$")

_PLAIN_VALUE = re.compile(r"^[^\s#'\"]+$")
_BAD_CHARS = re.compile(r"[\x00-\x1f\x7f]")


@dataclass
class EnvText:
    """A `.env` file as a list of lines that still carry their own line endings."""

    lines: list[str]
    eol: str = "\n"
    bom: bool = False

    @classmethod
    def from_bytes(cls, raw: bytes) -> "EnvText":
        bom = raw.startswith(codecs.BOM_UTF8)
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ConfigError(".env is not valid UTF-8; fix or remove it and run the setup again") from None
        lines = text.splitlines(keepends=True)
        eol = "\n"
        for line in lines:
            ending = line[len(_body(line)) :]
            if ending in ("\r\n", "\n"):
                eol = ending
                break
        return cls(lines=lines, eol=eol, bom=bom)

    def to_bytes(self) -> bytes:
        data = "".join(self.lines).encode("utf-8")
        return (codecs.BOM_UTF8 + data) if self.bom else data


def _body(line: str) -> str:
    parts = line.splitlines()
    return parts[0] if parts else ""


def read_env_text(path: Path) -> EnvText:
    """The current `.env` (an empty document when the file does not exist yet)."""
    if not path.exists():
        return EnvText(lines=[])
    if not path.is_file():
        raise ConfigError(f"{path.name} exists but is not a regular file")
    try:
        return EnvText.from_bytes(path.read_bytes())
    except OSError as exc:
        raise ConfigError(f"could not read {path.name}: {exc.strerror or type(exc).__name__}") from None


def format_env_value(value: str) -> str:
    """`value` as it must appear after `=` so that `load_dotenv` reads it back unchanged."""
    if value == "" or _BAD_CHARS.search(value):
        raise ConfigError("a value is empty or contains control characters and cannot be written to .env")
    if _PLAIN_VALUE.match(value):
        return value
    if '"' not in value:
        return f'"{value}"'
    if "'" not in value:
        return f"'{value}'"
    raise ConfigError("a value contains both ' and \" and cannot be written to .env safely")


def slots_mentioned(text: EnvText) -> set[int]:
    """Slot numbers that have at least one active `AI_<n>_*` line (possibly with an empty value)."""
    found: set[int] = set()
    for line in text.lines:
        match = _SLOT_LINE.match(_body(line))
        if match:
            found.add(int(match.group("slot")))
    return found


def choose_slot(existing: Iterable[AIEndpoint], mentioned: Iterable[int]) -> int:
    """Slot for a new endpoint: after every configured one, so existing priorities stay as they are.

    A slot that is only an empty placeholder (the `.env.example` template) is reused when it comes
    after the last configured slot; otherwise the next free number is used.
    """
    used = {ep.slot for ep in existing}
    last = max(used, default=0)
    placeholders = sorted(s for s in set(mentioned) - used if s > last)
    return placeholders[0] if placeholders else last + 1


def add_endpoint_lines(text: EnvText, slot: int, values: Mapping[str, str]) -> EnvText:
    """A copy of `text` with `values` (suffix -> raw value; empty ones are skipped) set for `slot`.

    Empty placeholder lines of that slot are filled in place; missing variables are added right
    after the slot's last line, or in a new block at the end of the file.
    """
    lines = list(text.lines)
    wanted = [(suffix, values[suffix]) for suffix in _SUFFIX_ORDER if values.get(suffix)]
    anchor: Optional[int] = None  # index of the last line that belongs to this slot
    pending: list[tuple[str, str]] = []

    for suffix, value in wanted:
        formatted = format_env_value(value)
        hit = _find_line(lines, slot, suffix)
        if hit is not None:
            match = _SLOT_LINE.match(_body(lines[hit]))
            assert match is not None
            if match.group("value").strip():
                raise ConfigError(f"AI_{slot}_{suffix} is already set in .env; refusing to overwrite it")
            ending = lines[hit][len(_body(lines[hit])) :]
            lines[hit] = f"{match.group('prefix')}AI_{slot}_{suffix}{match.group('eq')}{formatted}{ending}"
            anchor = hit if anchor is None else max(anchor, hit)
        else:
            pending.append((suffix, formatted))

    for suffix, formatted in pending:
        new_line = f"AI_{slot}_{suffix}={formatted}{text.eol}"
        if anchor is None:
            _ensure_final_eol(lines, text.eol)
            if lines and _body(lines[-1]).strip():
                lines.append(text.eol)  # blank line between the old content and the new block
            lines.append(new_line)
            anchor = len(lines) - 1
        else:
            if anchor == len(lines) - 1:
                _ensure_final_eol(lines, text.eol)
            lines.insert(anchor + 1, new_line)
            anchor += 1
    return EnvText(lines=lines, eol=text.eol, bom=text.bom)


def _find_line(lines: list[str], slot: int, suffix: str) -> Optional[int]:
    """Index of the first active line for AI_<slot>_<suffix> (the one the reader would use if it is set)."""
    for index, line in enumerate(lines):
        match = _SLOT_LINE.match(_body(line))
        if match and int(match.group("slot")) == slot and match.group("suffix") == suffix:
            return index
    return None


def _ensure_final_eol(lines: list[str], eol: str) -> None:
    if lines and lines[-1] == _body(lines[-1]):
        lines[-1] = lines[-1] + eol


def write_env_atomic(path: Path, data: bytes, verify: Optional[Callable[[Path], None]] = None) -> None:
    """Replace `path` with `data` atomically. `verify(temp_path)` may raise to cancel the replacement.

    The old file stays untouched on any failure. The new file is readable by the owner only
    (where the OS supports permissions). A symlinked `.env` is written through, not replaced.
    """
    target = path.resolve()
    tmp_name = ""
    try:
        fd, tmp_name = tempfile.mkstemp(prefix=".env.", suffix=".tmp", dir=target.parent)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(tmp_name, 0o600)
        except OSError:
            pass  # best effort: not every file system supports it
        if verify is not None:
            verify(Path(tmp_name))
        os.replace(tmp_name, target)
        tmp_name = ""
    except OSError as exc:
        raise ConfigError(f"could not write {path.name}: {exc.strerror or type(exc).__name__}; nothing was changed") from None
    finally:
        if tmp_name:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def verify_saved_endpoint(before: list[AIEndpoint], expected: AIEndpoint) -> Callable[[Path], None]:
    """Check, with the real `.env` reader, that the new file keeps every old endpoint and has the new one."""

    def check(candidate: Path) -> None:
        env: dict[str, str] = {}
        load_dotenv(candidate, env)
        after = {ep.slot: ep for ep in parse_ai_endpoints(env)}
        for old in before:
            if after.get(old.slot) != old:
                raise ConfigError("internal check failed: an existing AI endpoint would change; nothing was written")
        if after.get(expected.slot) != expected:
            raise ConfigError("internal check failed: the new endpoint would not be read back correctly; nothing was written")

    return check
