"""Run summary: aggregation, formatting and persistence for `parsextract report`."""

from __future__ import annotations

import json
import math
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from parsextract.core.models import DocState, DocumentResult, LexiconReport, RunSummary

LAST_RUN_FILE = "last_run.json"
FOREIGN_NOTE_THRESHOLD = 0.02  # show the non-Persian share in the terminal from 2% upwards


def build_summary(results: Iterable[DocumentResult], duration_s: float) -> RunSummary:
    summary = RunSummary(duration_s=round(duration_s, 2))
    for r in results:
        summary.total_files += 1
        if r.status == DocState.UNSUPPORTED:
            summary.unsupported += 1
            continue
        summary.processable += 1
        summary.api_calls += sum(a.api_calls for a in r.attempts)
        lex = r.lexicon
        if lex is not None:
            summary.lexicon_words = max(summary.lexicon_words, lex.dictionary_size)
            if lex.action == "evaluated" and lex.tokens:
                summary.lexicon_docs += 1
                summary.lexicon_tokens += lex.tokens
                summary.lexicon_known += lex.known_tokens
        if r.status == DocState.COMPLETED:
            summary.success += 1
            if r.kind is not None:
                summary.by_kind[r.kind.value] = summary.by_kind.get(r.kind.value, 0) + 1
            filled = sum(1 for p in r.pages if p.text.strip())
            summary.pages_processed += filled
            summary.pages_failed += max((r.total_pages or len(r.pages)) - filled, 0)
        else:
            summary.failed += 1
            summary.pages_failed += r.info.page_count or 0
    return summary


def format_rate(summary: RunSummary) -> str:
    """Never rounds up to 100% unless every processable file succeeded."""
    rate = summary.success_rate
    if rate is None:
        return "n/a (no processable files)"
    if summary.success == summary.processable:
        return "100%"
    return f"{math.floor(rate * 1000) / 10:g}%"


def format_percent(known: int, total: int) -> str:
    """Floors to one decimal and shows 100% only when every word is known."""
    if total <= 0:
        return "n/a"
    if known >= total:
        return "100%"
    return f"{math.floor(known / total * 1000) / 10:g}%"


def format_lexicon(report: LexiconReport) -> list[str]:
    """Terminal lines for one document's lexicon result."""
    if report.action == "learned":
        return [f"Lexicon: learned {report.new_words:,} new word(s) from this file "
                f"(dictionary: {report.dictionary_size:,} words)"]
    if report.action == "already_learned":
        return [f"Lexicon: this file was already learned (dictionary: {report.dictionary_size:,} words)"]
    if report.coverage is None:
        return [f"Lexicon coverage: n/a ({report.note})"]
    lines = [f"Lexicon coverage: {format_percent(report.known_tokens, report.tokens)} "
             f"({report.known_tokens:,} of {report.tokens:,} words) | dictionary: {report.dictionary_size:,} words"]
    if report.foreign_letter_ratio is not None and report.foreign_letter_ratio >= FOREIGN_NOTE_THRESHOLD:
        lines[0] += f" | non-Persian letters: {report.foreign_letter_ratio * 100:.1f}%"
    if report.note:
        lines.append(f"  note: {report.note}")
    return lines


def format_summary(summary: RunSummary, output_dir: Optional[str] = None) -> str:
    bar = "-" * 16
    lines = [
        f"{bar} PROCESSING SUMMARY {bar}",
        f"Total: {summary.total_files} | Successful: {summary.success} | Failed: {summary.failed}"
        f" | Unsupported: {summary.unsupported}",
        f"Native: {summary.by_kind.get('native', 0)} | OCR: {summary.by_kind.get('ocr', 0)}"
        f" | AI: {summary.by_kind.get('ai', 0)}",
        f"Success rate: {format_rate(summary)}  ({summary.success} of {summary.processable} processable files)",
        f"Pages: {summary.pages_processed} processed, {summary.pages_failed} failed"
        f" | API calls: {summary.api_calls} | Duration: {summary.duration_s:.2f}s",
    ]
    if summary.lexicon_docs:
        lines.append(
            f"Lexicon coverage: {format_percent(summary.lexicon_known, summary.lexicon_tokens)} over "
            f"{summary.lexicon_docs} document(s) | dictionary: {summary.lexicon_words:,} words"
        )
    if output_dir:
        lines.append(f"Output: {output_dir}")
    lines.append("-" * (len(lines[0])))
    return "\n".join(lines)


def _doc_brief(r: DocumentResult) -> dict[str, Any]:
    reason = None
    if r.status != DocState.COMPLETED:
        reason = (r.errors[0].get("message") if r.errors else None) or r.info.reason
    return {
        "path": r.info.relative_path,
        "status": r.status.value,
        "lexicon_coverage": r.lexicon.coverage if r.lexicon is not None and r.lexicon.action == "evaluated" else None,
        "method": r.method,
        "provider": r.provider,
        "reason": reason,
    }


def save_last_run(logs_dir: Path, summary: RunSummary, results: Iterable[DocumentResult], version: str) -> Path:
    logs_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": version,
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "summary": {
            "total_files": summary.total_files,
            "processable": summary.processable,
            "unsupported": summary.unsupported,
            "success": summary.success,
            "failed": summary.failed,
            "by_kind": summary.by_kind,
            "pages_processed": summary.pages_processed,
            "pages_failed": summary.pages_failed,
            "api_calls": summary.api_calls,
            "duration_s": summary.duration_s,
            "success_rate": summary.success_rate,
            "lexicon_docs": summary.lexicon_docs,
            "lexicon_tokens": summary.lexicon_tokens,
            "lexicon_known": summary.lexicon_known,
            "lexicon_words": summary.lexicon_words,
            "lexicon_coverage": summary.lexicon_coverage,
        },
        "documents": [_doc_brief(r) for r in results],
    }
    target = logs_dir / LAST_RUN_FILE
    fd, tmp = tempfile.mkstemp(dir=logs_dir, prefix=".last_run.", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, target)
    return target


def load_last_run(logs_dir: Path) -> Optional[dict[str, Any]]:
    target = logs_dir / LAST_RUN_FILE
    if not target.is_file():
        return None
    try:
        return json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def summary_from_dict(data: dict[str, Any]) -> RunSummary:
    s = data["summary"]
    return RunSummary(
        total_files=s["total_files"],
        processable=s["processable"],
        unsupported=s["unsupported"],
        success=s["success"],
        failed=s["failed"],
        by_kind=s.get("by_kind", {}),
        pages_processed=s.get("pages_processed", 0),
        pages_failed=s.get("pages_failed", 0),
        api_calls=s.get("api_calls", 0),
        duration_s=s.get("duration_s", 0.0),
        lexicon_docs=s.get("lexicon_docs", 0),
        lexicon_tokens=s.get("lexicon_tokens", 0),
        lexicon_known=s.get("lexicon_known", 0),
        lexicon_words=s.get("lexicon_words", 0),
    )
