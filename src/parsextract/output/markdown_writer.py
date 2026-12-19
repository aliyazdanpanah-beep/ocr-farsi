"""Markdown copy of every result, written next to the JSON file for use in RAG pipelines.

`parsextract process` writes ``report.json`` and ``report.md`` (same name, same folder). The Markdown
is rendered from the very same dictionary as the JSON, so the two cannot disagree. Layout:

* YAML front matter with the source, format, hash, language, extraction method and page count, so a
  chunker can attach it to every chunk as metadata;
* one ``# <file name>`` title, then one ``## Page N`` (PDF and images), ``## Slide N`` (PPTX) or
  ``## Sheet: <name>`` (XLSX) section per page, so chunks can be cut at headings and cited by page;
  single-flow formats (DOCX, TXT, MD, CSV) have no page headings;
* the normalized text of the page (``text``, not ``text_raw``); an XLSX sheet becomes a Markdown table;
* pages without text are left out and listed in ``empty_pages`` of the front matter, so numbering stays
  honest and no empty section is ingested.

A document that failed gets no Markdown (an old file from an earlier successful run is removed, because
a stale file would be ingested as if it were current).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable, Optional

from parsextract import __version__
from parsextract.core.models import DocumentResult, FileInfo
from parsextract.core.security import ensure_within
from parsextract.output.json_writer import atomic_write_text, plan_output_names
from parsextract.output.schemas import to_json_dict

_PAGE_WORD = {"pdf": "Page", "png": "Page", "jpg": "Page", "tiff": "Page", "webp": "Page", "bmp": "Page", "pptx": "Slide"}

# Lines that Markdown would read as structure instead of text: headings, horizontal rules and setext
# underlines, code fences and raw HTML. They get a backslash so the text stays text.
_STRUCTURAL = re.compile(r"^( {0,3})(#{1,6}(?=\s|$)|(?:[-*_]\s*){3,}$|=+\s*$|-+\s*$|`{3,}|~{3,}|<)")
_INLINE_SPECIAL = re.compile(r"([\\*`\[\]<>|])")
_LINE_SEPARATORS = {"\u2028": "\\u2028", "\u2029": "\\u2029", "\x85": "\\u0085"}


def _yaml_value(value: Any) -> str:
    """JSON is valid YAML, so strings (quoted), numbers and lists are written as JSON."""
    text = json.dumps(value, ensure_ascii=False)
    for char, escaped in _LINE_SEPARATORS.items():
        text = text.replace(char, escaped)
    return text


def _inline(text: str) -> str:
    """Text for a heading: one line, with the characters that would format it escaped."""
    return _INLINE_SPECIAL.sub(r"\\\1", " ".join(str(text).split()))


def _protect(text: str) -> str:
    lines = []
    for line in text.split("\n"):
        match = _STRUCTURAL.match(line)
        lines.append(line[: match.end(1)] + "\\" + line[match.end(1):] if match else line)
    return "\n".join(lines)


def _cell(value: Any) -> str:
    return str(value).strip().replace("|", "\\|").replace("\r", "").replace("\n", "<br>")


def _table(grid: list[list[Any]]) -> str:
    width = max(len(row) for row in grid)
    rows = [[*row, *([""] * (width - len(row)))] for row in grid]
    lines = ["| " + " | ".join(_cell(c) for c in rows[0]) + " |", "| " + " | ".join(["---"] * width) + " |"]
    lines += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows[1:]]
    return "\n".join(lines)


def _grid(page: dict[str, Any]) -> Optional[list[list[Any]]]:
    table = (page.get("meta") or {}).get("table")
    grid = table.get("grid") if isinstance(table, dict) else None
    return grid if grid and all(isinstance(r, list) for r in grid) else None


def _is_empty(page: dict[str, Any]) -> bool:
    return not page["text"].strip() and _grid(page) is None


def _heading(page: dict[str, Any], fmt: str) -> Optional[str]:
    if fmt == "xlsx":
        name = (page.get("meta") or {}).get("sheet") or f"Sheet {page['page_number']}"
        return f"Sheet: {_inline(name)}"
    word = _PAGE_WORD.get(fmt)
    return f"{word} {page['page_number']}" if word else None


def _body(page: dict[str, Any]) -> str:
    grid = _grid(page)
    if grid is not None:  # an XLSX sheet
        return _table(grid)
    text = page["text"].strip("\n")
    return text if (page.get("meta") or {}).get("markdown") else _protect(text)  # a source .md is already Markdown


def _front_matter(data: dict[str, Any], empty_pages: list[int]) -> str:
    source, extraction = data["source"], data["extraction"]
    fields: list[tuple[str, Any]] = [
        ("source", source["filename"]),
        ("path", source["relative_path"]),
        ("format", source["format"]),
        ("sha256", source["sha256"]),
        ("document_id", data["document_id"]),
        ("language", data.get("language")),
        ("extraction_method", extraction.get("method")),
        ("extraction_provider", extraction.get("provider")),
        ("pages", data["metrics"]["total_pages"]),
        ("empty_pages", empty_pages or None),
        ("generator", f"parsextract {__version__}"),
    ]
    return "---\n" + "".join(f"{key}: {_yaml_value(value)}\n" for key, value in fields if value is not None) + "---"


def render_markdown(data: dict[str, Any]) -> str:
    """The Markdown text for one result dictionary (the same dictionary the JSON file is made from)."""
    fmt = data["source"]["format"]
    pages = data["content"]["pages"]
    sections = [_front_matter(data, [p["page_number"] for p in pages if _is_empty(p)]), f"# {_inline(data['source']['filename'])}"]
    for page in pages:
        if _is_empty(page):
            continue
        heading = _heading(page, fmt)
        sections.append(f"## {heading}\n\n{_body(page)}" if heading else _body(page))
    return "\n\n".join(sections) + "\n"


class MarkdownWriter:
    def __init__(self, output_dir: Path, infos: Iterable[FileInfo]) -> None:
        self.output_dir = output_dir
        self._plan = plan_output_names(infos, ".md")

    def path_for(self, info: FileInfo) -> Path:
        rel = self._plan.get(info.relative_path)
        if rel is None:
            rel = Path(info.relative_path).with_suffix(".md").as_posix()
        return self.output_dir / rel

    def write(self, result: DocumentResult) -> Optional[Path]:
        target = self.path_for(result.info)
        ensure_within(self.output_dir, target)
        if not result.succeeded:
            target.unlink(missing_ok=True)  # never leave the Markdown of an earlier, successful run behind
            return None
        text = render_markdown(to_json_dict(result))
        target.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(target, text)
        return target
