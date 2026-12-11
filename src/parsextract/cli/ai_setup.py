"""`parsextract ai setup`: an interactive way to add one AI_<n>_* slot to `.env`.

The wizard only collects values and writes them in the format the rest of ParsExtract already
reads. Validation comes from `core/ai_endpoints.py` and `core/security.py`; the optional connection
test is the one used by `parsextract doctor` (`ai/doctor.py`). There is no second configuration
format, HTTP client or provider system here.
"""

from __future__ import annotations

import getpass
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

from parsextract.ai.doctor import check_endpoint, make_probe_image
from parsextract.ai.providers import build_ai_providers
from parsextract.cli import output
from parsextract.core.ai_endpoints import AI_STYLES, DEFAULT_STYLE, AIEndpoint, parse_ai_endpoints, validate_ai_endpoints
from parsextract.core.config import load_config, load_dotenv
from parsextract.core.env_file import (
    add_endpoint_lines,
    choose_slot,
    read_env_text,
    slots_mentioned,
    verify_saved_endpoint,
    write_env_atomic,
)
from parsextract.core.exceptions import ConfigError, SecurityError
from parsextract.core.security import is_local_host, redact, url_host, validate_endpoint_url

_STYLE_LABELS = {"openai": "OpenAI-compatible", "gemini": "Gemini"}
_URL_EXAMPLES = "e.g. https://api.openai.com/v1, https://api.groq.com/openai/v1, http://localhost:11434/v1"
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_WHITESPACE_OR_CONTROL = re.compile(r"[\s\x00-\x1f\x7f]")
_TAGS = {"ok": "[OK]  ", "warn": "[WARN]", "fail": "[FAIL]"}


class Terminal:
    """Reads the user's answers. Tests replace it with a scripted one."""

    def is_interactive(self) -> bool:
        return bool(sys.stdin) and sys.stdin.isatty()

    def ask(self, label: str) -> str:
        output.echo(label)
        return input("> ")

    def ask_secret(self, label: str) -> str:
        output.echo(label)
        return getpass.getpass("> ")  # not echoed


@dataclass
class SetupResult:
    saved: bool
    slot: Optional[int] = None
    tested: bool = False
    test_ok: bool = True


def run_ai_setup(terminal: Terminal, base_dir: Path, environ: Optional[Mapping[str, str]] = None) -> SetupResult:
    """Run the wizard. Raises ConfigError for problems the user must fix; lets KeyboardInterrupt/EOFError through."""
    if not terminal.is_interactive():
        raise ConfigError(
            "`parsextract ai setup` is interactive and needs a terminal. For CI or scripts, set "
            "AI_<n>_BASE_URL, AI_<n>_API_KEY and AI_<n>_MODEL in .env (see docs/ai-endpoints.md)."
        )

    env_path = base_dir / ".env"
    base_env = dict(os.environ if environ is None else environ)
    text = read_env_text(env_path)
    merged = dict(base_env)
    load_dotenv(env_path, merged)
    existing = parse_ai_endpoints(merged)  # raises ConfigError for a misspelt AI_<n>_* variable
    file_env: dict[str, str] = {}
    load_dotenv(env_path, file_env)
    file_endpoints = parse_ai_endpoints(file_env)
    slot = choose_slot(existing, slots_mentioned(text))

    output.echo("ParsExtract AI Setup")
    output.echo("--------------------")
    output.echo()
    output.echo("Let's configure an AI endpoint. It is added to .env as a new slot; existing endpoints are not changed.")
    _describe_existing(existing)
    output.echo("Press Ctrl+C at any time to cancel without changing anything.")
    output.echo()

    endpoint = _collect(terminal, existing, slot)
    _print_summary(endpoint, existing)
    duplicate = _duplicate_of(endpoint, existing)
    if duplicate:
        output.echo(f"Note: slot {duplicate.slot} already uses the same Base URL and model.")
    if not _confirm(terminal, "Save this configuration? [Y/n]:"):
        output.echo("Cancelled. .env was not changed.")
        return SetupResult(saved=False)

    values = {
        "BASE_URL": endpoint.base_url,
        "API_KEY": endpoint.api_key,
        "MODEL": endpoint.model,
        "STYLE": endpoint.style,
        "NAME": endpoint.name if endpoint.name != f"ai{slot}" else "",
    }
    new_text = add_endpoint_lines(text, slot, values)
    write_env_atomic(env_path, new_text.to_bytes(), verify_saved_endpoint(file_endpoints, endpoint))
    output.echo("Configuration saved successfully.")
    output.echo("AI fallback stays off until you use `parsextract process --ai` (or set ai.enabled = true).")
    output.echo()

    result = SetupResult(saved=True, slot=slot)
    try:
        if _confirm(terminal, "Would you like to test the connection? [Y/n]:"):
            result.tested = True
            result.test_ok = _test_connection(base_dir, base_env, endpoint.name)
        else:
            output.echo("Skipped. Test it any time with: parsextract doctor")
    except (KeyboardInterrupt, EOFError):
        output.echo()
        output.echo("Test skipped. The configuration was saved.")
    return result


# -- prompts ---------------------------------------------------------------------------
def _collect(terminal: Terminal, existing: list[AIEndpoint], slot: int) -> AIEndpoint:
    key = _ask_key(terminal)
    url = _ask_url(terminal)
    local = is_local_host(url_host(url))
    while not key and not local:
        output.error("this server needs an API key (only a local server can be used without one)")
        key = _ask_key(terminal)
    model = _ask_model(terminal)
    style = _ask_style(terminal)
    name = _ask_name(terminal, existing, slot)
    return AIEndpoint(slot=slot, name=name or f"ai{slot}", base_url=url, api_key=key, model=model, style=style)


def _ask_key(terminal: Terminal) -> str:
    while True:
        key = terminal.ask_secret("API Key (hidden; leave empty for a local server without authentication):").strip()
        if _WHITESPACE_OR_CONTROL.search(key):
            output.error("the key must not contain spaces or control characters (paste only the key itself)")
            continue
        return key


def _ask_url(terminal: Terminal) -> str:
    output.echo()
    while True:
        url = terminal.ask(f"Base URL ({_URL_EXAMPLES}):").strip()
        try:
            return validate_endpoint_url(url)
        except SecurityError as exc:
            output.error(str(exc))


def _ask_model(terminal: Terminal) -> str:
    output.echo()
    while True:
        model = terminal.ask("Model Name (exactly as the service names it; it must accept images):").strip()
        if not model:
            output.error("the model name is required")
        elif _CONTROL.search(model):
            output.error("the model name contains control characters")
        else:
            return model


def _ask_style(terminal: Terminal) -> str:
    output.echo()
    output.echo("API Style:")
    for number, style in enumerate(AI_STYLES, start=1):
        default = " (default)" if style == DEFAULT_STYLE else ""
        output.echo(f"[{number}] {_STYLE_LABELS.get(style, style)}{default}")
    while True:
        answer = terminal.ask("Select API Style:").strip().lower()
        if not answer:
            return DEFAULT_STYLE
        if answer in AI_STYLES:
            return answer
        if answer.isdigit() and 1 <= int(answer) <= len(AI_STYLES):
            return AI_STYLES[int(answer) - 1]
        output.error(f"choose a number from 1 to {len(AI_STYLES)} or one of: {', '.join(AI_STYLES)}")


def _ask_name(terminal: Terminal, existing: list[AIEndpoint], slot: int) -> str:
    output.echo()
    used = {ep.name for ep in existing}
    while True:
        name = terminal.ask("Provider name (optional; letters, digits, '_', '-', '.'):").strip()
        effective = name or f"ai{slot}"
        candidate = AIEndpoint(slot=slot, name=effective, base_url="https://example.invalid", model="m", api_key="k")
        try:
            validate_ai_endpoints([candidate])  # the same name rules as at run time
        except ConfigError as exc:
            output.error(str(exc))
            continue
        if effective in used:
            hint = "" if name else " (that is the default label; enter a provider name)"
            output.error(f"the name {effective!r} is already used by another slot{hint}")
            continue
        return name


def _confirm(terminal: Terminal, label: str) -> bool:
    output.echo()
    while True:
        answer = terminal.ask(label).strip().lower()
        if answer in ("", "y", "yes"):
            return True
        if answer in ("n", "no"):
            return False
        output.error("please answer y or n")


# -- output ----------------------------------------------------------------------------
def _describe_existing(existing: list[AIEndpoint]) -> None:
    if not existing:
        output.echo("No AI endpoint is configured yet.")
        return
    output.echo("Existing endpoints (fallback order):")
    for ep in existing:
        state = "" if ep.is_complete() else "  [incomplete: left unchanged]"
        output.echo(f"  {ep.slot}. {ep.name}  {ep.host or '-'}  {ep.model or '-'}{state}")


def _print_summary(endpoint: AIEndpoint, existing: list[AIEndpoint]) -> None:
    position = sum(1 for ep in existing if ep.slot < endpoint.slot) + 1
    output.echo()
    output.echo("Configuration summary")
    output.echo("---------------------")
    output.echo(f"Slot: AI_{endpoint.slot}_*  (fallback position {position})")
    output.echo(f"Base URL: {endpoint.base_url}")
    output.echo(f"API Key: {'********' if endpoint.api_key else '(none)'}")
    output.echo(f"Model: {endpoint.model}")
    output.echo(f"API Style: {endpoint.style}")
    output.echo(f"Name: {endpoint.name}")


def _duplicate_of(endpoint: AIEndpoint, existing: list[AIEndpoint]) -> Optional[AIEndpoint]:
    for ep in existing:
        if ep.base_url.rstrip("/") == endpoint.base_url.rstrip("/") and ep.model == endpoint.model:
            return ep
    return None


# -- connection test (the doctor's check, for the new endpoint only) --------------------
def _test_connection(base_dir: Path, base_env: dict[str, str], name: str) -> bool:
    try:
        config = load_config(base_dir, environ=dict(base_env))
        providers = build_ai_providers(config)
        provider = providers[name]
    except (ConfigError, KeyError) as exc:
        output.error(f"could not prepare the test: {exc}. The configuration was saved; run `parsextract doctor`.")
        return False
    output.echo("Testing with a small synthetic test image (no document data is sent)...")
    try:
        image = make_probe_image()
    except ImportError:
        output.error("Pillow is required for this check: pip install 'parsextract[ai]'. The configuration was saved.")
        return False
    try:
        check = check_endpoint(provider, image, config.extraction.timeout_seconds)
    except Exception as exc:  # noqa: BLE001 - never lose the saved configuration to a crash in the test
        output.echo(f"{_TAGS['fail']} {name}  unexpected error ({type(exc).__name__})")
        return False
    message = redact(check.message, config.secrets)
    output.echo(f"{_TAGS[check.level]} {check.name}  {check.host}  {check.model}  ({check.duration_ms} ms)\n         {message}")
    output.echo("This checks connectivity, key and image input only; Persian quality is not measured.")
    if check.level == "fail":
        output.echo("The configuration was saved; fix the problem in .env and run `parsextract doctor`.")
    return check.level != "fail"
