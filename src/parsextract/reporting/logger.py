"""Live terminal reporting plus a persistent JSONL log.

`Reporter` is a no-op base (used by tests and library callers); `ConsoleReporter` prints
the live view and appends one JSON object per event to `logs/run-*.jsonl`.
Every string is passed through secret redaction before it is written anywhere.
"""

from __future__ import annotations

import json
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional, TextIO

from parsextract.core.models import (
    DocState,
    DocumentResult,
    ExtractionResult,
    FileInfo,
    RunSummary,
    ValidationReport,
)
from parsextract.core.security import redact
from parsextract.reporting.summary import format_lexicon, format_summary

_LEVELS = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "SUCCESS": 20, "ERROR": 40}


class Reporter:
    """No-op reporter. Subclass and override what you need."""

    def run_start(self, version: str) -> None: ...
    def scan_start(self, data_dir: Path) -> None: ...
    def scan_done(self, processable: int, unsupported: list[FileInfo]) -> None: ...
    def document_start(self, index: int, total: int, info: FileInfo) -> None: ...
    def stage_start(self, stage: Any, is_fallback: bool) -> None: ...
    def stage_skipped(self, stage: Any) -> None: ...
    def stage_error(self, stage: Any, code: str, message: str) -> None: ...
    def stage_result(self, stage: Any, result: ExtractionResult, report: ValidationReport) -> None: ...
    def external_send(self, provider: str, document_id: str, pages: Optional[int]) -> None: ...
    def document_end(self, result: DocumentResult) -> None: ...
    def run_end(self, summary: RunSummary, output_dir: Optional[str]) -> None: ...
    def info(self, message: str, **fields: Any) -> None: ...
    def warning(self, message: str, **fields: Any) -> None: ...
    def error(self, message: str, **fields: Any) -> None: ...
    def debug(self, message: str, **fields: Any) -> None: ...
    def close(self) -> None: ...


class RecordingReporter(Reporter):
    """Collects (event, payload) tuples; handy in tests."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def _rec(self, event: str, **payload: Any) -> None:
        self.events.append((event, payload))

    def names(self) -> list[str]:
        return [e for e, _ in self.events]

    def scan_done(self, processable, unsupported):
        self._rec("scan_done", processable=processable, unsupported=[i.relative_path for i in unsupported])

    def document_start(self, index, total, info):
        self._rec("document_start", index=index, total=total, path=info.relative_path)

    def stage_start(self, stage, is_fallback):
        self._rec("stage_start", method=stage.method, provider=stage.provider, fallback=is_fallback)

    def stage_skipped(self, stage):
        self._rec("stage_skipped", method=stage.method, reason=stage.skip_reason)

    def stage_error(self, stage, code, message):
        self._rec("stage_error", method=stage.method, code=code, message=message)

    def stage_result(self, stage, result, report):
        self._rec("stage_result", method=stage.method, passed=report.passed, reasons=report.reasons)

    def external_send(self, provider, document_id, pages):
        self._rec("external_send", provider=provider, document_id=document_id, pages=pages)

    def document_end(self, result):
        self._rec("document_end", status=result.status.value, path=result.info.relative_path)

    def run_end(self, summary, output_dir):
        self._rec("run_end", success=summary.success, failed=summary.failed)


class ConsoleReporter(Reporter):
    def __init__(
        self,
        stream: Optional[TextIO] = None,
        log_path: Optional[Path] = None,
        verbose: bool = False,
        level: str = "INFO",
        secrets: Iterable[str] = (),
    ) -> None:
        self.stream = stream or sys.stdout
        self.verbose = verbose
        self.log_threshold = _LEVELS.get(level.upper(), 20)
        self.secrets = [s for s in secrets if s]
        self._lock = threading.Lock()
        self._log_fh: Optional[TextIO] = None
        self._doc: Optional[str] = None
        self.log_path = log_path
        if log_path is not None:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            self._log_fh = log_path.open("a", encoding="utf-8")

    # -- low level --------------------------------------------------------------------
    def _clean(self, value: Any) -> Any:
        if isinstance(value, str):
            return redact(value, self.secrets)
        if isinstance(value, dict):
            return {k: self._clean(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self._clean(v) for v in value]
        if isinstance(value, Path):
            return str(value)
        return value

    def _emit(self, level: str, event: str, message: str, **fields: Any) -> None:
        message = redact(message, self.secrets)
        number = _LEVELS[level]
        with self._lock:
            if number >= 20 or self.verbose:
                self.stream.write(f"[{level}] {message}\n")
                self.stream.flush()
            if self._log_fh is not None and number >= self.log_threshold:
                record = {
                    "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                    "level": level,
                    "event": event,
                    "document": self._doc,
                    "message": message,
                    **{k: self._clean(v) for k, v in fields.items()},
                }
                self._log_fh.write(json.dumps(record, ensure_ascii=False) + "\n")
                self._log_fh.flush()

    def _plain(self, text: str) -> None:
        with self._lock:
            self.stream.write(text + "\n")
            self.stream.flush()

    # -- generic ----------------------------------------------------------------------
    def info(self, message: str, **fields: Any) -> None:
        self._emit("INFO", fields.pop("event", "info"), message, **fields)

    def warning(self, message: str, **fields: Any) -> None:
        self._emit("WARNING", fields.pop("event", "warning"), message, **fields)

    def error(self, message: str, **fields: Any) -> None:
        self._emit("ERROR", fields.pop("event", "error"), message, **fields)

    def debug(self, message: str, **fields: Any) -> None:
        self._emit("DEBUG", fields.pop("event", "debug"), message, **fields)

    # -- run level --------------------------------------------------------------------
    def run_start(self, version: str) -> None:
        self._plain(f"ParsExtract v{version}")
        self._emit("DEBUG", "run_start", f"log file: {self.log_path}" if self.log_path else "no log file", version=version)

    def scan_start(self, data_dir: Path) -> None:
        self.info(f"Scanning {data_dir}/ ...", event="scan_start", data_dir=str(data_dir))

    def scan_done(self, processable: int, unsupported: list[FileInfo]) -> None:
        self.info(f"Found {processable} supported documents.", event="scan_done", processable=processable)
        for info in unsupported:
            self.warning(
                f"Unsupported file skipped: {info.relative_path} ({info.reason})",
                event="unsupported_file", path=info.relative_path, reason=info.reason,
            )

    def run_end(self, summary: RunSummary, output_dir: Optional[str]) -> None:
        self._doc = None
        self._plain("")
        self._plain(format_summary(summary, output_dir))
        self._emit("DEBUG", "run_end", "run finished", total=summary.total_files, success=summary.success,
                   failed=summary.failed, unsupported=summary.unsupported)

    # -- document level ---------------------------------------------------------------
    def document_start(self, index: int, total: int, info: FileInfo) -> None:
        self._doc = info.relative_path
        self._plain("")
        self._plain(f"[{index}/{total}] {info.relative_path}")
        self._emit("DEBUG", "document_start", f"format={info.format} size={info.size}B pages={info.page_count}",
                   index=index, total=total, sha256=info.sha256)

    def stage_start(self, stage: Any, is_fallback: bool) -> None:
        verb = "Fallback" if is_fallback else "Strategy"
        self.info(f"{verb}: {stage.label}", event="stage_start", method=stage.method, provider=stage.provider)

    def stage_skipped(self, stage: Any) -> None:
        self.info(f"Skipped {stage.label}: {stage.skip_reason}", event="stage_skipped",
                  method=stage.method, provider=stage.provider, reason=stage.skip_reason)

    def stage_error(self, stage: Any, code: str, message: str) -> None:
        self.warning(f"{stage.label} failed: {message}", event="stage_error",
                     method=stage.method, provider=stage.provider, code=code)

    def stage_result(self, stage: Any, result: ExtractionResult, report: ValidationReport) -> None:
        got = sum(1 for p in result.pages if p.text.strip())
        expected = result.expected_pages if result.expected_pages is not None else len(result.pages)
        self.info(f"Extracted pages: {got}/{expected}", event="stage_pages", method=stage.method)
        for check in report.checks:
            self.debug(f"check {check.name}: {'ok' if check.passed else 'FAIL'} - {check.detail}",
                       event="check", check=check.name, passed=check.passed)
        if report.passed:
            self.info("Validation: PASSED", event="validation", passed=True, internal_score=report.score)
        else:
            for reason in report.reasons:
                self.warning(f"Validation rejected output - {reason}", event="validation",
                             passed=False, internal_score=report.score)

    def external_send(self, provider: str, document_id: str, pages: Optional[int]) -> None:
        self.warning(f"Sending document content to external service: {provider}",
                     event="external_send", provider=provider, document_id=document_id, pages=pages)

    def document_end(self, result: DocumentResult) -> None:
        seconds = result.duration_ms / 1000
        if result.status == DocState.COMPLETED:
            self._emit("SUCCESS", "document_end", f"Completed in {seconds:.2f}s",
                       status="COMPLETED", method=result.method, provider=result.provider, duration_ms=result.duration_ms)
            self._lexicon(result)
        else:
            reason = result.errors[0]["message"] if result.errors else "unknown error"
            self._emit("ERROR", "document_end", f"Failed after {seconds:.2f}s: {reason}",
                       status=result.status.value, duration_ms=result.duration_ms)
        self._doc = None

    def _lexicon(self, result: DocumentResult) -> None:
        report = result.lexicon
        if report is None:
            return
        for line in format_lexicon(report):
            self.info(line, event="lexicon", action=report.action, coverage=report.coverage,
                      tokens=report.tokens, known_tokens=report.known_tokens,
                      dictionary_size=report.dictionary_size, reliable=report.reliable)
        if report.unknown_sample:
            self.debug("Unknown words (most frequent): " + " ".join(report.unknown_sample), event="lexicon_unknown")

    def close(self) -> None:
        if self._log_fh is not None:
            self._log_fh.close()
            self._log_fh = None
