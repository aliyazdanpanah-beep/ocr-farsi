"""Native PDF extraction from the text layer (no OCR)."""

from __future__ import annotations

import time
import unicodedata

from parsextract.core.exceptions import ExtractionError
from parsextract.core.models import ExtractionContext, ExtractionResult, FileInfo, PageContent
from parsextract.extractors.base import BaseExtractor


def normalize_pdf_text(text: str) -> str:
    """NFKC folds Arabic presentation forms (U+FB50-FEFF) back to base letters,
    then applies Persian-specific normalisation (Arabic→Persian characters,
    ZWNJ preservation, word-boundary spacing)."""
    from parsextract.core.persian_normalizer import normalize_persian

    return normalize_persian(text)


class NativePDFExtractor(BaseExtractor):
    name = "native_pdf"
    provider = "pypdf"
    supported_formats = frozenset({"pdf"})

    def extract(self, info: FileInfo, ctx: ExtractionContext) -> ExtractionResult:
        started = time.monotonic()
        try:
            from pypdf import PdfReader
        except ImportError as exc:  # pragma: no cover
            raise ExtractionError("missing_dependency", "pypdf is not installed") from exc

        try:
            reader = PdfReader(str(info.path))
            if reader.is_encrypted and not reader.decrypt(""):
                raise ExtractionError("encrypted_pdf", "PDF is password-protected")
            total = len(reader.pages)
        except ExtractionError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ExtractionError("corrupt_pdf", f"cannot parse PDF: {type(exc).__name__}") from exc

        if total > ctx.page_limit:
            raise ExtractionError("too_many_pages", f"{total} pages exceeds the limit of {ctx.page_limit}")

        wanted = ctx.page_filter
        pages: list[PageContent] = []
        page_errors: dict[int, str] = {}
        for number, page in enumerate(reader.pages, start=1):
            if wanted is not None and number not in wanted:
                continue
            try:
                text = normalize_pdf_text(page.extract_text() or "")
            except Exception as exc:  # noqa: BLE001 - one bad page must not sink the document
                text = ""
                page_errors[number] = type(exc).__name__
            pages.append(PageContent(number, text, None, self.name))

        meta = {"page_errors": page_errors} if page_errors else {}
        return ExtractionResult(
            pages=pages,
            method=self.name,
            provider=self.provider,
            expected_pages=len(wanted) if wanted is not None else total,
            duration_ms=int((time.monotonic() - started) * 1000),
            meta=meta,
        )
