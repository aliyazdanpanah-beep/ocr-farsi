"""Atomic output files (JSON, and the Markdown copy) with collision-safe file naming."""

from __future__ import annotations

import json
import os
import tempfile
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Iterable

from parsextract.core.models import DocumentResult, FileInfo
from parsextract.core.security import ensure_within
from parsextract.output.schemas import to_json_dict, validate_output_dict


def plan_output_names(infos: Iterable[FileInfo], suffix: str = ".json") -> dict[str, str]:
    """Map relative input path -> relative output path (POSIX).

    `dir/report.pdf` -> `dir/report.json`. If two inputs would collide
    (`report.pdf` and `report.docx`), the extension is kept: `report.pdf.json`.
    The same plan with suffix ".md" names the Markdown copy next to each JSON file.
    """
    infos = list(infos)
    stems = Counter(
        (PurePosixPath(i.relative_path).parent.as_posix(), PurePosixPath(i.relative_path).stem.lower())
        for i in infos
    )
    plan: dict[str, str] = {}
    for info in infos:
        rel = PurePosixPath(info.relative_path)
        key = (rel.parent.as_posix(), rel.stem.lower())
        name = f"{rel.name}{suffix}" if stems[key] > 1 else f"{rel.stem}{suffix}"
        plan[info.relative_path] = (rel.parent / name).as_posix()
    return plan


def atomic_write_text(target: Path, text: str) -> None:
    """Write `text` to `target` through a temporary file in the same folder, so a reader never sees half a file."""
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


class JsonWriter:
    def __init__(self, output_dir: Path, infos: Iterable[FileInfo]) -> None:
        self.output_dir = output_dir
        self._plan = plan_output_names(infos)

    def path_for(self, info: FileInfo) -> Path:
        rel = self._plan.get(info.relative_path)
        if rel is None:
            rel = PurePosixPath(info.relative_path).with_suffix(".json").as_posix()
        return self.output_dir / rel

    def write(self, result: DocumentResult) -> Path:
        data = to_json_dict(result)
        validate_output_dict(data)
        target = self.path_for(result.info)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        ensure_within(self.output_dir, target)
        target.parent.mkdir(parents=True, exist_ok=True)

        atomic_write_text(target, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        return target
