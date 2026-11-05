"""Reusable application core. The CLI is a thin wrapper around `run_process`."""

from __future__ import annotations

import time
from typing import Optional

from parsextract import __version__
from parsextract.ai.providers import build_ai_providers
from parsextract.core.config import Config
from parsextract.core.models import DocState, DocumentResult, RunSummary
from parsextract.extractors import default_extractors
from parsextract.ocr.providers import build_ocr_providers
from parsextract.output.json_writer import JsonWriter
from parsextract.pipeline.orchestrator import Orchestrator
from parsextract.pipeline.strategy import Registry
from parsextract.reporting.logger import Reporter
from parsextract.reporting.summary import build_summary, save_last_run
from parsextract.scanner.discovery import discover
from parsextract.scanner.file_detection import identify
from parsextract.validation.quality import QualityValidator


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
    """Scan the data directory, process every supported file, write JSON, return the summary."""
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

    orchestrator = Orchestrator(config, registry, QualityValidator(config.validation), reporter)
    writer = JsonWriter(config.output_path, processable)

    results: list[DocumentResult] = [orchestrator.unsupported_result(i) for i in unsupported]
    for number, info in enumerate(processable, start=1):
        result = orchestrator.process_document(info, number, len(processable))
        try:
            writer.write(result)
        except Exception as exc:  # noqa: BLE001 - an output problem must not stop the run
            result.status = DocState.FAILED
            result.errors.append({"code": "output_write_failed", "message": f"{type(exc).__name__}: {exc}"})
            reporter.error(f"Could not write output for {info.relative_path}: {exc}", event="output_write_failed")
        results.append(result)

    summary = build_summary(results, time.monotonic() - started)
    try:
        save_last_run(config.logs_path, summary, results, __version__)
    except OSError as exc:
        reporter.warning(f"Could not save run report: {exc}")
    reporter.run_end(summary, config.paths.output_dir)
    return summary, results
