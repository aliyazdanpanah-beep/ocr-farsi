"""Terminal helpers for the CLI (messages that are not part of the live pipeline report)."""

from __future__ import annotations

import sys
from typing import Any, Optional

from parsextract.core.models import RunSummary
from parsextract.reporting.summary import format_summary


def echo(message: str = "", err: bool = False) -> None:
    stream = sys.stderr if err else sys.stdout
    stream.write(message + "\n")
    stream.flush()


def error(message: str) -> None:
    echo(f"[ERROR] {message}", err=True)


def print_last_run(data: dict[str, Any], summary: RunSummary, output_dir: Optional[str] = None) -> None:
    echo(f"ParsExtract report (v{data.get('version', '?')}, finished {data.get('finished_at', '?')})")
    echo()
    echo(format_summary(summary, output_dir))
    problems = [d for d in data.get("documents", []) if d["status"] != "COMPLETED"]
    if problems:
        echo()
        echo("Files that need attention:")
        for doc in problems:
            echo(f"  - {doc['path']}: {doc['status']} ({doc.get('reason') or 'no reason recorded'})")
