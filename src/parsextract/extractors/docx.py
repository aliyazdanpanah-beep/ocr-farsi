"""DOCX: paragraphs and tables, in document order.

Table structure is preserved in ``meta["tables"]`` so consumers can reconstruct
columns and rows without parsing the flattened text.
"""

from __future__ import annotations

import time

from parsextract.core.exceptions import ExtractionError
from parsextract.core.models import ExtractionContext, ExtractionResult, FileInfo, PageContent
from parsextract.core.persian_normalizer import normalize_persian
from parsextract.extractors.base import BaseExtractor


def _raw_cell(text: str) -> str:
    return text.strip()


def _norm_cell(text: str) -> str:
    return normalize_persian(text.strip())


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
        tables: list[dict] = []
        body = document.element.body
        for child in body.iterchildren():
            if child.tag == qn("w:p"):
                lines.append(Paragraph(child, document).text)
            elif child.tag == qn("w:tbl"):
                tbl = Table(child, document)
                raw_rows = [[_raw_cell(cell.text) for cell in row.cells] for row in tbl.rows]
                norm_rows = [[_norm_cell(cell.text) for cell in row.cells] for row in tbl.rows]
                # Determine column count from the widest row
                col_count = max((len(r) for r in raw_rows), default=0)
                header = norm_rows[0] if norm_rows else []
                tables.append(
                    {
                        "rows": len(raw_rows),
                        "columns": col_count,
                        "header": header,
                        "data": norm_rows[1:] if len(norm_rows) > 1 else [],
                        "grid": norm_rows,
                    }
                )
                lines.extend(" | ".join(r) for r in raw_rows)

        text = "\n".join(lines).strip("\n")
        meta = {
            "paragraph_count": sum(1 for _ in document.paragraphs),
            "tables": tables,
            "table_count": len(tables),
        }
        return ExtractionResult(
            pages=[PageContent(1, text, None, self.name, meta)],
            method=self.name,
            provider=self.provider,
            expected_pages=1,
            duration_ms=int((time.monotonic() - started) * 1000),
        )
