"""Reusable application core. The CLI is a thin wrapper around `run_process`."""

from __future__ import annotations

import time
from typing import Optional

from parsextract import __version__
from parsextract.ai.providers import build_ai_providers
from parsextract.core.ai_endpoints import validate_ai_endpoints
from parsextract.core.config import Config
from parsextract.core.exceptions import ConfigError
from parsextract.core.models import DocState, DocumentResult, RunSummary
from parsextract.extractors import default_extractors
from parsextract.lexicon import LexiconService
from parsextract.ocr.providers import OCR_REGISTRY, bina_first, build_ocr_providers
from parsextract.output.json_writer import JsonWriter
from parsextract.output.markdown_writer import MarkdownWriter
from parsextract.pipeline.orchestrator import Orchestrator
from parsextract.pipeline.strategy import Registry
from parsextract.reporting.logger import Reporter
from parsextract.reporting.summary import build_summary, save_last_run
from parsextract.scanner.discovery import discover
from parsextract.scanner.file_detection import identify
from parsextract.validation.quality import QualityValidator


def validate_provider_names(config: Config) -> None:
    """Fail fast on a misspelt OCR provider name (e.g. "tessract") instead of skipping that stage."""
    unknown = [n for n in config.ocr.providers if n not in OCR_REGISTRY]
    if unknown:
        raise ConfigError(
            f"unknown provider(s) in ocr.providers: {', '.join(unknown)} (available: {', '.join(sorted(OCR_REGISTRY))})"
        )


def validate_ai_setup(config: Config) -> None:
    """When AI is enabled, every AI_<n>_* slot must be complete and safe (see core/ai_endpoints.py)."""
    if config.ai.enabled:
        validate_ai_endpoints(config.ai_endpoints, config.legacy_ai_variables)


def enable_bina(config: Config) -> Optional[str]:
    """Put Bina first in the OCR chain (Tesseract stays as the fallback) for `process --bina`.

    Returns why Bina cannot run right now (None when it can). It is not an error: the pipeline
    skips an unavailable engine and the run continues with Tesseract.
    """
    config.ocr.providers = bina_first(config.ocr.providers)
    return OCR_REGISTRY["bina"](config).unavailable_reason()


def default_registry(config: Config) -> Registry:
    return Registry(
        extractors=default_extractors(),
        ocr_providers=build_ocr_providers(config),
        ai_providers=build_ai_providers(config),
    )


def run_process(
    config: Config,
    reporter: Optional[Reporter] = None,
    registry: Optional[Registry] = None,
) -> tuple[RunSummary, list[DocumentResult]]:
    """Scan the data directory, process every supported file, write JSON and Markdown, return the summary."""
    reporter = reporter or Reporter()
    registry = registry or default_registry(config)
    started = time.monotonic()
    reporter.run_start(__version__)

    reporter.scan_start(config.paths.data_dir)
    paths = discover(config.data_path, exclude_dir=config.output_path)
    infos = [identify(p, config.data_path, config) for p in paths]
    unsupported = [i for i in infos if i.is_unsupported]
    processable = [i for i in infos if i.is_processable]
    reporter.scan_done(len(processable), unsupported)

    lexicon = LexiconService.from_config(config, reporter)
    if lexicon is not None:
        # Trusted documents (Word/Excel/text/Markdown) go first so the dictionary they build is
        # already available when scans and PDFs of the same run are measured. The sort is stable.
        processable.sort(key=lambda i: 0 if lexicon.is_learnable(i) else 1)

    orchestrator = Orchestrator(
        config, registry, QualityValidator(config.validation, config.extraction.languages), reporter, lexicon
    )
    writer = JsonWriter(config.output_path, processable)
    markdown = MarkdownWriter(config.output_path, processable)

    results: list[DocumentResult] = [orchestrator.unsupported_result(i) for i in unsupported]
    for number, info in enumerate(processable, start=1):
        result = orchestrator.process_document(info, number, len(processable))
        try:
            writer.write(result)
        except Exception as exc:  # noqa: BLE001 - an output problem must not stop the run
            result.status = DocState.FAILED
            result.errors.append({"code": "output_write_failed", "message": f"{type(exc).__name__}: {exc}"})
            reporter.error(f"Could not write output for {info.relative_path}: {exc}", event="output_write_failed")
        else:
            try:
                markdown.write(result)
            except Exception as exc:  # noqa: BLE001
                result.status = DocState.FAILED
                result.errors.append({"code": "markdown_write_failed", "message": f"{type(exc).__name__}: {exc}"})
                reporter.error(f"Could not write Markdown for {info.relative_path}: {exc}", event="markdown_write_failed")
        results.append(result)

    summary = build_summary(results, time.monotonic() - started)
    try:
        save_last_run(config.logs_path, summary, results, __version__)
    except OSError as exc:
        reporter.warning(f"Could not save run report: {exc}")
    reporter.run_end(summary, config.paths.output_dir)
    return summary, results
