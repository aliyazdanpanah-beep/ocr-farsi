"""Command line interface. Contains no business logic: it parses arguments and calls the core."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional, Sequence

from parsextract import __version__
from parsextract.ai.doctor import run_doctor
from parsextract.app import enable_bina, run_process, validate_ai_setup, validate_provider_names
from parsextract.cli import ai_setup, docs_notice, output
from parsextract.core.ai_endpoints import validate_ai_endpoints
from parsextract.core.config import SPACING_MODES, load_config
from parsextract.core.exceptions import ConfigError
from parsextract.core.security import redact
from parsextract.ocr import bina_model
from parsextract.reporting.logger import ConsoleReporter
from parsextract.reporting.summary import load_last_run, summary_from_dict

EXIT_OK = 0
EXIT_FAILED_DOCS = 1
EXIT_USAGE = 2
EXIT_INTERRUPTED = 130  # same as a shell reports for Ctrl+C

_GITIGNORE_LINES = [".env", "output/*", "logs/*", "lexicon/*", "models/*"]

_CONFIG_TEMPLATE = """\
# ParsExtract configuration. Priority: CLI > this file > environment/.env > defaults.
# AI endpoints (URL, API key, model) are never read from this file; declare them in .env (AI_1_*, AI_2_*, ...).

[paths]
data_dir = "data"
output_dir = "output"
logs_dir = "logs"

[extraction]
languages = ["fa"]
max_file_size_mb = 200
max_pages = 2000
timeout_seconds = 120

[ocr]
providers = ["tesseract"]   # `parsextract process --bina` puts "bina" in front for one run
dpi = 300
# Optional Bina engine (CC BY-NC 4.0: NON-COMMERCIAL use only). Setup: docs/bina.md
# bina_model_dir = "models/bina"
# bina_reader = "reader.onnx"   # or "reader.int8.onnx" (faster, slightly less accurate)
# bina_single = false           # true = main detector only (about 2x faster, weaker on tables)
# bina_threads = 4

[ai]
enabled = false      # documents are only sent to external services when this is true
max_pages = 20
temperature = 0.0    # transcription should be deterministic
max_tokens = 4096    # per page; a reply cut at this limit is rejected
# Which models are used, and in which order, is decided by the AI_<n>_* slots in .env.

[validation]
min_chars = 20
min_page_chars = 10
max_empty_page_ratio = 0.3
max_invalid_char_ratio = 0.02
require_persian = false
min_persian_ratio = 0.3

[normalize]
spacing = "rules"    # off | rules | segment

[lexicon]
enabled = true       # learn words from Word/Excel/text/Markdown files; report coverage for the rest
path = "lexicon/lexicon.sqlite"   # built from your own documents: keep it out of git
learn_from = ["docx", "xlsx", "txt", "md"]
min_count = 2        # a word becomes known after this many occurrences
min_words = 2000     # below this dictionary size the percentage is marked unreliable

[logging]
level = "INFO"
"""

_ENV_TEMPLATE = (
    "# AI fallback (used only with --ai). Each numbered slot is one model; the order is the fallback order.\n"
    "# Any service with an OpenAI-compatible chat API works: OpenAI, Groq, OpenRouter, Together, Ollama, vLLM, ...\n"
    "# The model must accept images. A local server (localhost) needs no API key.\n"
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


class DocsArgumentParser(argparse.ArgumentParser):
    """Appends the docs link to every -h/--help page (sub-parsers inherit this class)."""

    def format_help(self) -> str:
        return super().format_help() + "\n" + docs_notice.notice(sys.stdout) + "\n"


def build_parser() -> argparse.ArgumentParser:
    parser = DocsArgumentParser(
        prog="parsextract",
        description="Extract text from Persian documents into structured JSON (RAG ingestion layer).",
    )
    parser.add_argument("--version", action="version", version=f"parsextract {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="create data/, output/, logs/ and a sample config")
    p_init.add_argument("directory", nargs="?", default=".", help="project directory (default: current)")

    p_proc = sub.add_parser("process", help="scan the input folder and extract every supported file")
    p_proc.add_argument("--config", type=Path, help="path to a TOML config file")
    p_proc.add_argument("--data-dir", help="input directory (default: data)")
    p_proc.add_argument("--output-dir", help="output directory (default: output)")
    p_proc.add_argument("--logs-dir", help="log directory (default: logs)")
    p_proc.add_argument("-v", "--verbose", action="store_true", help="show technical details")
    ai = p_proc.add_mutually_exclusive_group()
    ai.add_argument("--ai", action="store_true", help="enable AI fallback (sends content to external services)")
    ai.add_argument("--no-ai", action="store_true", help="disable AI fallback (overrides config)")
    ai.add_argument("--ai-only", action="store_true", help="use AI providers only (skips native and OCR extraction)")
    p_proc.add_argument(
        "--bina",
        action="store_true",
        help="read scans with the Bina OCR engine first (non-commercial licence); Tesseract is the fallback",
    )
    p_proc.add_argument("--no-lexicon", action="store_true", help="do not learn words or report lexicon coverage")
    p_proc.add_argument(
        "--spacing",
        choices=SPACING_MODES,
        help="Persian spacing normalisation: off (legacy), rules (default) or segment (opt-in dictionary)",
    )

    p_doc = sub.add_parser("doctor", help="check the AI endpoints in .env with one tiny test image (no document data is sent)")
    p_doc.add_argument("--config", type=Path, help="path to a TOML config file")

    p_bina = sub.add_parser("bina", help="set up and check the optional Bina OCR engine (non-commercial licence)")
    bina_sub = p_bina.add_subparsers(dest="bina_command", required=True)
    p_bdl = bina_sub.add_parser("download", help="download the pinned Bina 0.4 Microscopy model files")
    p_bdl.add_argument("--config", type=Path, help="path to a TOML config file")
    p_bdl.add_argument("--dir", help="target folder (default: ocr.bina_model_dir, i.e. models/bina)")
    p_bdl.add_argument(
        "--accept-license",
        action="store_true",
        help=f"confirm that you will use Bina for non-commercial purposes only ({bina_model.BINA_LICENSE})",
    )
    p_bck = bina_sub.add_parser("check", help="show whether Bina is ready to run")
    p_bck.add_argument("--config", type=Path, help="path to a TOML config file")

    p_ai = sub.add_parser("ai", help="set up AI endpoints (the AI_<n>_* variables in .env)")
    ai_sub = p_ai.add_subparsers(dest="ai_command", required=True)
    ai_sub.add_parser(
        "setup",
        help="interactive wizard: add an AI endpoint to .env (the key is typed hidden)",
        description=(
            "Interactive wizard. Asks for API key (hidden), base URL, model name, API style and an optional name, "
            "then adds them to .env as the next free AI_<n>_* slot. Existing endpoints are never changed. "
            "Needs a terminal; for CI or scripts edit .env by hand (see docs/ai-endpoints.md)."
        ),
    )

    p_rep = sub.add_parser("report", help="show the summary of the last run")
    p_rep.add_argument("--config", type=Path)
    p_rep.add_argument("--logs-dir")
    return parser


# -- commands --------------------------------------------------------------------------
def cmd_init(args: argparse.Namespace) -> int:
    root = Path(args.directory).resolve()
    created: list[str] = []
    for name in ("data", "output", "logs", "config"):
        d = root / name
        if not d.exists():
            d.mkdir(parents=True)
            created.append(f"{name}/")
    for rel, content in (("config/parsextract.toml", _CONFIG_TEMPLATE), (".env.example", _ENV_TEMPLATE)):
        target = root / rel
        if not target.exists():
            target.write_text(content, encoding="utf-8")
            created.append(rel)

    gitignore = root / ".gitignore"
    existing = gitignore.read_text(encoding="utf-8").splitlines() if gitignore.exists() else []
    missing = [line for line in _GITIGNORE_LINES if line not in existing]
    if missing:
        with gitignore.open("a", encoding="utf-8") as fh:
            if existing and existing[-1] != "":
                fh.write("\n")
            fh.write("\n".join(missing) + "\n")
        created.append(".gitignore (updated)")

    if created:
        output.echo("Created: " + ", ".join(created))
    else:
        output.echo("Nothing to do: project structure already exists.")
    output.echo("Put your files in data/ and run: parsextract process")
    return EXIT_OK


def _overrides(args: argparse.Namespace) -> dict[str, dict]:
    paths = {k: v for k, v in (("data_dir", args.data_dir), ("output_dir", args.output_dir), ("logs_dir", args.logs_dir)) if v}
    overrides: dict[str, dict] = {}
    if paths:
        overrides["paths"] = paths
    if args.verbose:
        overrides["logging"] = {"level": "DEBUG"}
    if args.spacing:
        overrides["normalize"] = {"spacing": args.spacing}
    if args.no_lexicon:
        overrides["lexicon"] = {"enabled": False}
    if args.ai_only:
        overrides["ai"] = {"enabled": True, "ai_only": True}
    elif args.ai:
        overrides["ai"] = {"enabled": True}
    elif args.no_ai:
        overrides["ai"] = {"enabled": False}
    return overrides


def cmd_process(args: argparse.Namespace) -> int:
    if args.bina and args.ai_only:
        output.error("--bina cannot be combined with --ai-only (AI-only runs skip local OCR)")
        return EXIT_USAGE
    try:
        config = load_config(Path.cwd(), args.config, _overrides(args))
        validate_provider_names(config)
        validate_ai_setup(config)
    except ConfigError as exc:
        output.error(str(exc))
        return EXIT_USAGE
    bina_problem = enable_bina(config) if args.bina else None

    data_dir = config.data_path
    if not data_dir.is_dir():
        output.error(f"input directory not found: {data_dir} (run `parsextract init` first)")
        return EXIT_USAGE

    log_path = config.logs_path / f"run-{datetime.now().strftime('%Y%m%d-%H%M%S')}.jsonl"
    reporter = ConsoleReporter(
        log_path=log_path, verbose=args.verbose, level=config.logging.level, secrets=config.secrets
    )
    if args.bina:
        reporter.warning(bina_model.BINA_NOTICE, event="bina_license")
        if bina_problem:
            reporter.warning(f"Bina is not available ({bina_problem}); using Tesseract instead.", event="bina_unavailable")
    if config.ai.enabled:
        targets = ", ".join(f"{e.name} ({e.host}, {e.model})" for e in config.ai_endpoints) or "no endpoint configured"
        reporter.warning(
            "AI fallback is ENABLED: pages that local extraction cannot read may be sent to: " + targets,
            event="ai_enabled",
        )
    try:
        summary, _ = run_process(config, reporter)
    finally:
        reporter.close()
    return EXIT_FAILED_DOCS if summary.failed else EXIT_OK


def cmd_doctor(args: argparse.Namespace) -> int:
    try:
        config = load_config(Path.cwd(), args.config)
        validate_ai_endpoints(config.ai_endpoints, config.legacy_ai_variables)
    except ConfigError as exc:
        output.error(str(exc))
        return EXIT_USAGE
    if not config.ai_endpoints:
        output.error("no AI endpoint is configured (set AI_1_BASE_URL, AI_1_API_KEY and AI_1_MODEL in .env)")
        return EXIT_USAGE
    output.echo(f"Checking {len(config.ai_endpoints)} AI endpoint(s) with a small synthetic test image (no document data is sent)...")
    try:
        checks = run_doctor(config)
    except ImportError:
        output.error("Pillow is required for this check: pip install 'parsextract[ai]'")
        return EXIT_USAGE
    tags = {"ok": "[OK]  ", "warn": "[WARN]", "fail": "[FAIL]"}
    for c in checks:
        message = redact(c.message, config.secrets)
        output.echo(f"{tags[c.level]} {c.name}  {c.host}  {c.model}  ({c.duration_ms} ms)\n         {message}")
    output.echo("This checks connectivity, key and image input only; Persian quality is not measured.")
    return EXIT_FAILED_DOCS if any(c.level == "fail" for c in checks) else EXIT_OK


def cmd_bina(args: argparse.Namespace) -> int:
    try:
        config = load_config(Path.cwd(), args.config)
    except ConfigError as exc:
        output.error(str(exc))
        return EXIT_USAGE
    model_dir = config.bina_model_path
    if args.bina_command == "download":
        if args.dir:
            model_dir = Path(args.dir).expanduser()
            model_dir = model_dir if model_dir.is_absolute() else Path.cwd() / model_dir
        output.echo(bina_model.BINA_NOTICE)
        if not args.accept_license:
            output.error("re-run with --accept-license to confirm you will use Bina for non-commercial purposes only")
            return EXIT_USAGE
        output.echo(f"Downloading {bina_model.BINA_REPO_ID} (revision {bina_model.BINA_REVISION[:7]}) into {model_dir} ...")
        try:
            bina_model.download_model(model_dir)
        except ConfigError as exc:
            output.error(str(exc))
            return EXIT_FAILED_DOCS
        output.echo("Done. Use it with: parsextract process --bina")
        return EXIT_OK
    # check
    ready, reason = bina_model.describe_status(model_dir, config.ocr.bina_reader)
    output.echo(bina_model.BINA_NOTICE)
    if ready:
        output.echo(f"[OK]   Bina is ready ({model_dir}, {config.ocr.bina_reader}). Use: parsextract process --bina")
        return EXIT_OK
    output.echo(f"[FAIL] Bina is not ready: {reason}")
    output.echo("       `process --bina` still works: it falls back to Tesseract.")
    return EXIT_FAILED_DOCS


def cmd_ai(args: argparse.Namespace) -> int:
    # Only `ai setup` exists. The wizard collects values; validation, the .env format and the
    # connection test are the existing ones (core/ai_endpoints.py, core/env_file.py, ai/doctor.py).
    try:
        result = ai_setup.run_ai_setup(ai_setup.Terminal(), Path.cwd())
    except (KeyboardInterrupt, EOFError):
        output.echo()
        output.echo("Cancelled. .env was not changed.")
        return EXIT_INTERRUPTED
    except ConfigError as exc:
        output.error(str(exc))
        return EXIT_USAGE
    return EXIT_FAILED_DOCS if result.tested and not result.test_ok else EXIT_OK


def cmd_report(args: argparse.Namespace) -> int:
    try:
        config = load_config(Path.cwd(), args.config, {"paths": {"logs_dir": args.logs_dir}} if args.logs_dir else None)
    except ConfigError as exc:
        output.error(str(exc))
        return EXIT_USAGE
    data = load_last_run(config.logs_path)
    if data is None:
        output.error(f"no previous run found in {config.logs_path} (run `parsextract process` first)")
        return EXIT_USAGE
    output.print_last_run(data, summary_from_dict(data), config.paths.output_dir)
    return EXIT_OK


def main(argv: Optional[Sequence[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    handlers = {"init": cmd_init, "process": cmd_process, "report": cmd_report, "doctor": cmd_doctor, "bina": cmd_bina, "ai": cmd_ai}
    code = handlers[args.command](args)
    docs_notice.print_notice()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
