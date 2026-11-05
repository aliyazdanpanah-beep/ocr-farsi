"""Run summary: aggregation, formatting and persistence for `parsextract report`."""

from __future__ import annotations

import json
import math
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from parsextract.core.models import DocState, DocumentResult, RunSummary

LAST_RUN_FILE = "last_run.json"


def build_summary(results: Iterable[DocumentResult], duration_s: float) -> RunSummary:
    summary = RunSummary(duration_s=round(duration_s, 2))
    for r in results:
        summary.total_files += 1
        if r.status == DocState.UNSUPPORTED:
            summary.unsupported += 1
            continue
        summary.processable += 1
        summary.api_calls += sum(a.api_calls for a in r.attempts)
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
    )
