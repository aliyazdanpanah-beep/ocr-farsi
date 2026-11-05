"""Find candidate input files. The scanner never modifies or deletes anything."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional


def discover(data_dir: Path, exclude_dir: Optional[Path] = None) -> list[Path]:
    """Return all regular, non-hidden files below `data_dir`, sorted for stable runs.

    Hidden files/directories (name starts with '.') are skipped, as is `exclude_dir`
    (e.g. the output directory when it is nested inside the data directory).
    Symlinks are returned as-is; file detection decides whether they are acceptable.
    """
    if not data_dir.is_dir():
        return []
    exclude = exclude_dir.resolve() if exclude_dir else None
    found: list[Path] = []
    for root, dirs, files in os.walk(data_dir, followlinks=False):
        root_path = Path(root)
        dirs[:] = sorted(
            d
            for d in dirs
            if not d.startswith(".") and not (exclude and (root_path / d).resolve() == exclude)
        )
        for name in sorted(files):
            if name.startswith("."):
                continue
            path = root_path / name
            if path.is_file():
                found.append(path)
    return sorted(found, key=lambda p: p.relative_to(data_dir).as_posix())
