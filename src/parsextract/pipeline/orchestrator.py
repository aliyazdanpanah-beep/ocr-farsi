"""Runs one document through its strategy chain with validation and fallback."""

from __future__ import annotations

import hashlib
import time
import traceback
from typing import Optional

from parsextract.core.config import Config
from parsextract.core.exceptions import ExtractionError
from parsextract.core.interfaces import Validator
from parsextract.core.models import (
    PROBLEM_UNSUPPORTED,
    Attempt,
    AttemptStatus,
    DocState,
    DocumentResult,
    ExtractionContext,
    FileInfo,
    PageContent,
    StageKind,
)
from parsextract.core.security import redact
from parsextract.normalize import normalize_result
from parsextract.pipeline.fallback import build_merged_result, keep_partial, merge_pages
from parsextract.pipeline.state import DocumentState, state_for_kind
from parsextract.pipeline.strategy import Registry, Stage, build_chain
from parsextract.reporting.logger import Reporter
from parsextract.validation.checks import detect_language


def make_document_id(info: FileInfo) -> str:
    return hashlib.sha256(f"{info.relative_path}:{info.sha256}".encode("utf-8")).hexdigest()[:16]


def _ms(start: float) -> int:
    return int((time.monotonic() - start) * 1000)


class Orchestrator:
    def __init__(self, config: Config, registry: Registry, validator: Validator, reporter: Optional[Reporter] = None) -> None:
        self.config = config
        self.registry = registry
        self.validator = validator
        self.reporter = reporter or Reporter()

    def unsupported_result(self, info: FileInfo) -> DocumentResult:
        """Result for a file whose format is not supported (reported, but no output file)."""
        return DocumentResult(
            info=info,
            document_id=make_document_id(info),
            status=DocState.UNSUPPORTED,
            errors=[{"code": PROBLEM_UNSUPPORTED, "message": info.reason or "unsupported format"}],
        )

    # ------------------------------------------------------------------------------
    def process_document(self, info: FileInfo, index: int = 1, total: int = 1) -> DocumentResult:
        """Never raises: any failure is captured in the returned DocumentResult."""
        started = time.monotonic()
        doc_id = make_document_id(info)
        result = DocumentResult(info=info, document_id=doc_id, status=DocState.FAILED)
        state = DocumentState()
        self.reporter.document_start(index, total, info)
        try:
            self._run(info, doc_id, result, state)
        except Exception as exc:  # noqa: BLE001 - last line of defence: isolate the document
            message = redact(f"unexpected internal error: {type(exc).__name__}: {exc}", self.config.secrets)
            self.reporter.debug(traceback.format_exc(), event="traceback")
            self._fail(result, state, "internal_error", message)
        result.duration_ms = _ms(started)
        self.reporter.document_end(result)
        return result

    # ------------------------------------------------------------------------------
    def _fail(self, result: DocumentResult, state: DocumentState, code: str, message: str, details=None) -> None:
        if not state.is_terminal:
            try:
                state.transition(DocState.FAILED, message)
            except Exception:  # noqa: BLE001
                state.current = DocState.FAILED
        result.status = DocState.FAILED
        result.pages = []
        entry = {"code": code, "message": message}
        if details:
            entry["details"] = details
        result.errors.append(entry)

    def _run(self, info: FileInfo, doc_id: str, result: DocumentResult, state: DocumentState) -> None:
        cfg = self.config

        if info.problem == PROBLEM_UNSUPPORTED:
            state.transition(DocState.UNSUPPORTED, info.reason or "")
            result.status = DocState.UNSUPPORTED
            result.errors.append({"code": info.problem, "message": info.reason or "unsupported format"})
            return
        if info.problem:
            self._fail(result, state, info.problem, info.reason or info.problem)
            return

        state.transition(DocState.PROCESSING)
        chain = build_chain(info, cfg, self.registry)
        runnable = [s for s in chain if not s.skip_reason]
        if not runnable:
            for stage in chain:
                result.attempts.append(Attempt(stage.method, stage.provider, AttemptStatus.SKIPPED, stage.skip_reason))
            if chain:
                detail = "; ".join(f"{s.label}: {s.skip_reason}" for s in chain)
                message = f"no extraction method is available for this file ({detail})"
            else:
                message = f"no extractor is registered for format '{info.format}'"
            self._fail(result, state, "no_available_method", message)
            return

        kept: dict[int, PageContent] = {}
        methods: list[str] = []
        bad_pages: list[int] = []
        ran_any = False

        for stage in chain:
            if stage.skip_reason:
                result.attempts.append(Attempt(stage.method, stage.provider, AttemptStatus.SKIPPED, stage.skip_reason))
                self.reporter.stage_skipped(stage)
                continue

            state.transition(state_for_kind(stage.kind), stage.label)
            self.reporter.stage_start(stage, is_fallback=ran_any)
            ran_any = True
            if stage.kind == StageKind.AI:
                self.reporter.external_send(stage.provider, doc_id, len(bad_pages) or info.page_count)

            ctx = ExtractionContext(
                config=cfg,
                languages=cfg.extraction.languages,
                timeout=cfg.extraction.timeout_seconds,
                page_limit=cfg.extraction.max_pages,
                page_filter=frozenset(bad_pages) if kept and bad_pages else None,
                reporter=self.reporter,
            )

            t0 = time.monotonic()
            try:
                raw = stage.runner(info, ctx)  # type: ignore[misc]
            except ExtractionError as exc:
                self._record_error(result, stage, exc.code, exc.message, t0)
                continue
            except Exception as exc:  # noqa: BLE001 - engines may raise anything
                self.reporter.debug(traceback.format_exc(), event="traceback")
                self._record_error(result, stage, "unexpected_error", f"{type(exc).__name__}: {exc}", t0)
                continue

            for page in raw.pages:
                page.method = page.method or stage.method
            methods.append(stage.method)
            pages = merge_pages(kept, raw.pages, cfg.validation.min_page_chars)
            expected = info.page_count if info.page_count is not None else raw.expected_pages
            merged = build_merged_result(pages, raw, methods, expected)
            normalize_result(merged, cfg.normalize.spacing)

            state.transition(DocState.VALIDATING)
            report = self.validator.validate(merged, info)
            self.reporter.stage_result(stage, merged, report)

            if report.passed:
                result.attempts.append(Attempt(stage.method, stage.provider, AttemptStatus.SUCCESS, None,
                                               _ms(t0), report.score, len(raw.pages), raw.api_calls))
                state.transition(DocState.COMPLETED)
                result.status = DocState.COMPLETED
                result.pages = merged.pages
                result.method = stage.method
                result.provider = raw.provider
                result.kind = stage.kind
                result.methods_used = list(dict.fromkeys(methods))
                result.total_pages = expected or len(merged.pages)
                result.language = detect_language(merged.full_text)
                return

            result.attempts.append(Attempt(stage.method, stage.provider, AttemptStatus.REJECTED,
                                           "; ".join(report.reasons), _ms(t0), report.score, len(raw.pages), raw.api_calls))
            if keep_partial(report):
                kept = pages
                bad_pages = report.bad_pages
            else:
                kept, bad_pages, methods = {}, [], []  # earlier output is untrustworthy: start over

        reasons = [
            f"{a.method}[{a.provider}] {a.status.value}: {a.reason}" for a in result.attempts if a.reason
        ]
        self._fail(
            result, state, "all_methods_failed",
            f"all {len(runnable)} extraction method(s) failed or were rejected",
            details=reasons,
        )

    def _record_error(self, result: DocumentResult, stage: Stage, code: str, message: str, t0: float) -> None:
        message = redact(message, self.config.secrets)
        result.attempts.append(Attempt(stage.method, stage.provider, AttemptStatus.ERROR, f"{code}: {message}", _ms(t0)))
        self.reporter.stage_error(stage, code, message)
