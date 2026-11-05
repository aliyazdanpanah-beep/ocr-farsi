"""DOCX: paragraphs and tables, in document order."""

from __future__ import annotations

import time

from parsextract.core.exceptions import ExtractionError
from parsextract.core.models import ExtractionContext, ExtractionResult, FileInfo, PageContent
from parsextract.extractors.base import BaseExtractor


class DocxExtractor(BaseExtractor):
    name = "docx"
    provider = "python-docx"
    supported_formats = frozenset({"docx"})

    def extract(self, info: FileInfo, ctx: ExtractionContext) -> ExtractionResult:
        started = time.monotonic()
        try:
            from docx import Document
            from docx.oxml.ns import qn
            from docx.table import Table
            from docx.text.paragraph import Paragraph
        except ImportError as exc:  # pragma: no cover - dependency is mandatory
            raise ExtractionError("missing_dependency", "python-docx is not installed") from exc

        try:
            document = Document(str(info.path))
        except Exception as exc:  # noqa: BLE001
            raise ExtractionError("corrupt_docx", f"cannot open DOCX: {type(exc).__name__}") from exc

        lines: list[str] = []
        tables: list[list[list[str]]] = []
        body = document.element.body
        for child in body.iterchildren():
            if child.tag == qn("w:p"):
                lines.append(Paragraph(child, document).text)
            elif child.tag == qn("w:tbl"):
                rows = [
                    [cell.text.strip() for cell in row.cells]
                    for row in Table(child, document).rows
                ]
                tables.append(rows)
                lines.extend(" | ".join(r) for r in rows)

        text = "\n".join(lines).strip("\n")
        meta = {"paragraph_count": sum(1 for _ in document.paragraphs), "tables": tables}
        return ExtractionResult(
            pages=[PageContent(1, text, None, self.name, meta)],
            method=self.name,
            provider=self.provider,
            expected_pages=1,
            duration_ms=int((time.monotonic() - started) * 1000),
        )
