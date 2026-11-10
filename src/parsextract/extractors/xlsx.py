"""XLSX: one 'page' per sheet, rows/columns preserved in meta.

Each sheet's table structure (headers, columns, grid) is exposed in
``meta["table"]`` so consumers can reconstruct the spreadsheet layout.
"""

from __future__ import annotations

import time

from parsextract.core.exceptions import ExtractionError
from parsextract.core.models import ExtractionContext, ExtractionResult, FileInfo, PageContent
from parsextract.core.persian_normalizer import normalize_persian
from parsextract.extractors.base import BaseExtractor


def _raw_cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _cell(value: object) -> str:
    return normalize_persian(_raw_cell(value))


class XlsxExtractor(BaseExtractor):
    name = "xlsx"
    provider = "openpyxl"
    supported_formats = frozenset({"xlsx"})

    def extract(self, info: FileInfo, ctx: ExtractionContext) -> ExtractionResult:
        started = time.monotonic()
        try:
            from openpyxl import load_workbook
        except ImportError as exc:  # pragma: no cover
            raise ExtractionError("missing_dependency", "openpyxl is not installed") from exc

        try:
            workbook = load_workbook(str(info.path), read_only=True, data_only=True)
        except Exception as exc:  # noqa: BLE001
            raise ExtractionError("corrupt_xlsx", f"cannot open XLSX: {type(exc).__name__}") from exc

        pages: list[PageContent] = []
        try:
            for index, sheet in enumerate(workbook.worksheets, start=1):
                raw_rows = [[_raw_cell(v) for v in row] for row in sheet.iter_rows(values_only=True)]
                while raw_rows and not any(raw_rows[-1]):
                    raw_rows.pop()
                raw_rows = [r for r in raw_rows if any(r)]
                norm_rows = [[_cell(v) for v in row] for row in raw_rows]
                col_count = max((len(r) for r in raw_rows), default=0)
                header = norm_rows[0] if norm_rows else []
                text = "\n".join(" | ".join(r).rstrip(" |") for r in raw_rows)
                meta = {
                    "sheet": sheet.title,
                    "rows": len(raw_rows),
                    "columns": col_count,
                    "table": {
                        "header": header,
                        "data": norm_rows[1:] if len(norm_rows) > 1 else [],
                        "grid": norm_rows,
                    },
                }
                pages.append(PageContent(index, text, None, self.name, meta))
        finally:
            workbook.close()

        return ExtractionResult(
            pages=pages,
            method=self.name,
            provider=self.provider,
            expected_pages=len(pages),
            duration_ms=int((time.monotonic() - started) * 1000),
        )
