"""PPTX: one page per slide.

Text comes from the slide's shapes in file order (the order the author created them, which for
ordinary slides is title first), including shapes inside groups. Tables keep their structure in
``meta["tables"]`` and appear in the text as ``cell | cell`` rows, like in DOCX. Speaker notes are
returned in ``meta["notes"]``, not mixed into the slide text. Slide-number, date and footer
placeholders are skipped because they repeat on every slide. Pictures are not read: a slide made of
images has no text (OCR for presentations is not supported).
"""

from __future__ import annotations

import time
from typing import Any

from parsextract.core.exceptions import ExtractionError
from parsextract.core.models import ExtractionContext, ExtractionResult, FileInfo, PageContent
from parsextract.core.persian_normalizer import normalize_persian
from parsextract.extractors.base import BaseExtractor

_REPEATED_PLACEHOLDERS = ("SLIDE_NUMBER", "FOOTER", "DATE")


def _shape_kind(shape: Any) -> Any:
    try:
        return shape.shape_type
    except NotImplementedError:  # python-pptx cannot classify some exotic shapes
        return None


def _is_repeated_placeholder(shape: Any) -> bool:
    if not getattr(shape, "is_placeholder", False):
        return False
    kind = shape.placeholder_format.type
    return getattr(kind, "name", "") in _REPEATED_PLACEHOLDERS


def _table(shape: Any, lines: list[str], tables: list[dict]) -> None:
    raw_rows = [[cell.text.strip() for cell in row.cells] for row in shape.table.rows]
    norm_rows = [[normalize_persian(cell) for cell in row] for row in raw_rows]
    tables.append(
        {
            "rows": len(raw_rows),
            "columns": max((len(r) for r in raw_rows), default=0),
            "header": norm_rows[0] if norm_rows else [],
            "data": norm_rows[1:] if len(norm_rows) > 1 else [],
            "grid": norm_rows,
        }
    )
    lines.extend(" | ".join(row) for row in raw_rows)


def _collect(shapes: Any, lines: list[str], tables: list[dict]) -> None:
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    for shape in shapes:
        if _shape_kind(shape) == MSO_SHAPE_TYPE.GROUP:
            _collect(shape.shapes, lines, tables)
        elif _is_repeated_placeholder(shape):
            continue
        elif getattr(shape, "has_table", False) and shape.has_table:
            _table(shape, lines, tables)
        elif getattr(shape, "has_text_frame", False) and shape.has_text_frame:
            for paragraph in shape.text_frame.paragraphs:
                text = paragraph.text.replace("\v", "\n").strip()  # \v is how python-pptx marks a soft line break
                if text:
                    lines.append(text)


def _notes(slide: Any) -> str:
    if not slide.has_notes_slide:
        return ""
    frame = slide.notes_slide.notes_text_frame
    return frame.text.replace("\v", "\n").strip() if frame is not None else ""


class PptxExtractor(BaseExtractor):
    name = "pptx"
    provider = "python-pptx"
    supported_formats = frozenset({"pptx"})

    def extract(self, info: FileInfo, ctx: ExtractionContext) -> ExtractionResult:
        started = time.monotonic()
        try:
            from pptx import Presentation
        except ImportError as exc:  # pragma: no cover - dependency is mandatory
            raise ExtractionError("missing_dependency", "python-pptx is not installed") from exc
        try:
            presentation = Presentation(str(info.path))
        except Exception as exc:  # noqa: BLE001
            raise ExtractionError("corrupt_pptx", f"cannot open PPTX: {type(exc).__name__}") from exc

        slides = list(presentation.slides)
        if len(slides) > ctx.page_limit:
            raise ExtractionError("too_many_pages", f"{len(slides)} slides exceeds the limit of {ctx.page_limit}")

        pages: list[PageContent] = []
        for number, slide in enumerate(slides, start=1):
            lines: list[str] = []
            tables: list[dict] = []
            try:
                _collect(slide.shapes, lines, tables)
                notes = _notes(slide)
            except Exception as exc:  # noqa: BLE001
                raise ExtractionError("corrupt_pptx", f"cannot read slide {number}: {type(exc).__name__}") from exc
            meta: dict[str, Any] = {"table_count": len(tables)}
            if tables:
                meta["tables"] = tables
            if notes:
                meta["notes"] = notes
            pages.append(PageContent(number, "\n".join(lines).strip(), None, self.name, meta))
        return ExtractionResult(
            pages=pages,
            method=self.name,
            provider=self.provider,
            expected_pages=len(slides),
            duration_ms=int((time.monotonic() - started) * 1000),
        )
