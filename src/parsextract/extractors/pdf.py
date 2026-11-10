"""Native PDF extraction from the text layer (no OCR).

Two engines are used when available. ``pypdfium2`` exposes per-character boxes, which
lets us recover word gaps that exist only as empty space in the page layout (no space
character in the text layer). ``pypdf`` remains the primary engine for compatibility.
For each page the candidate with the better internal quality score wins, so a broken
engine cannot degrade a document whose other engine reads it correctly.
"""

from __future__ import annotations

import re
import statistics
import time
import unicodedata

from parsextract.core.exceptions import ExtractionError
from parsextract.core.models import ExtractionContext, ExtractionResult, FileInfo, PageContent
from parsextract.extractors.base import BaseExtractor

_WHITESPACE = " \t\r\n\f\v"
_LETTER_RUN = re.compile(r"[^\W\d_]{20,}", re.UNICODE)

# Extra space is inserted when the nearest edges of two glyph boxes are farther apart
# than this fraction of the median glyph height (i.e. roughly the font size).
_GEOMETRY_GAP_FACTOR = 0.35


def normalize_pdf_text(text: str) -> str:
    """Legacy PDF text normalisation helper (kept for library compatibility).

    The pipeline now normalises after extraction (see ``parsextract.normalize``).
    """
    from parsextract.core.persian_normalizer import normalize_persian

    return normalize_persian(text)


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


# -- geometry --------------------------------------------------------------------------
def geometry_text(page) -> str:
    """Extract text from a ``pypdfium2`` page, adding spaces for visual word gaps.

    ``page`` must be a ``pypdfium2.PdfPage``; the text page is closed before returning.
    """
    textpage = page.get_textpage()
    try:
        count = textpage.count_chars()
        chars: list[tuple[str, tuple[float, float, float, float]]] = []
        for index in range(count):
            chars.append((textpage.get_text_range(index, 1), textpage.get_charbox(index)))
    finally:
        textpage.close()

    heights = [box[3] - box[1] for ch, box in chars if ch.strip()]
    median_height = statistics.median(heights) if heights else 0.0
    threshold = _GEOMETRY_GAP_FACTOR * median_height

    parts: list[str] = []
    previous: str = ""
    previous_box: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    for ch, box in chars:
        if (
            previous
            and threshold > 0
            and previous not in _WHITESPACE
            and ch not in _WHITESPACE
        ):
            gap = max(previous_box[0], box[0]) - min(previous_box[2], box[2])
            same_line = not (box[3] < previous_box[1] or box[1] > previous_box[3])
            if same_line and gap > threshold:
                parts.append(" ")
        parts.append(ch)
        previous, previous_box = ch, box
    return _normalize_newlines("".join(parts))


# -- quality scoring (engine selection only) -------------------------------------------
def _invalid_char_count(text: str) -> int:
    bad = 0
    for ch in text:
        if ch == "\ufffd":
            bad += 1
        elif ch in "\n\r\t":
            continue
        elif unicodedata.category(ch) in {"Cc", "Co"}:
            bad += 1
    return bad


def _score_text(text: str) -> float:
    """Heuristic score for choosing between two engines (higher is better)."""
    if not text.strip():
        return -10.0
    length = len(text)
    invalid = _invalid_char_count(text) / length
    letters = [ch for ch in text if ch.isalpha()]
    persian = sum(1 for ch in letters if 0x0600 <= ord(ch) <= 0x06FF) / max(len(letters), 1)
    glued = sum(len(m.group(0)) for m in _LETTER_RUN.finditer(text))
    glued_ratio = glued / max(sum(len(ch) for ch in letters), 1)
    space_factor = min(1.0, text.count(" ") / max(length * 0.08, 1.0))
    return 2.0 * persian + space_factor - 6.0 * invalid - 2.0 * glued_ratio


# -- engines ---------------------------------------------------------------------------
def _extract_pypdf(info: FileInfo, ctx: ExtractionContext) -> tuple[int, dict[int, str], dict[int, str]]:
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
    texts: dict[int, str] = {}
    page_errors: dict[int, str] = {}
    for number, page in enumerate(reader.pages, start=1):
        if wanted is not None and number not in wanted:
            continue
        try:
            texts[number] = _normalize_newlines(page.extract_text() or "")
        except Exception as exc:  # noqa: BLE001 - one bad page must not sink the document
            texts[number] = ""
            page_errors[number] = type(exc).__name__
    return total, texts, page_errors


def _extract_pypdfium2(info: FileInfo, ctx: ExtractionContext) -> dict[int, str]:
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(str(info.path))
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError("corrupt_pdf", f"cannot render PDF: {type(exc).__name__}") from exc
    texts: dict[int, str] = {}
    try:
        total = len(pdf)
        if total > ctx.page_limit:
            raise ExtractionError("too_many_pages", f"{total} pages exceeds the limit of {ctx.page_limit}")
        for index in range(total):
            number = index + 1
            if ctx.page_filter is not None and number not in ctx.page_filter:
                continue
            page = pdf[index]
            try:
                texts[number] = geometry_text(page)
            finally:
                page.close()
    finally:
        pdf.close()
    return texts


class NativePDFExtractor(BaseExtractor):
    name = "native_pdf"
    provider = "pypdf"
    supported_formats = frozenset({"pdf"})

    def extract(self, info: FileInfo, ctx: ExtractionContext) -> ExtractionResult:
        started = time.monotonic()
        total, primary, page_errors = _extract_pypdf(info, ctx)

        geometry: dict[int, str] = {}
        try:
            geometry = _extract_pypdfium2(info, ctx)
        except Exception:  # noqa: BLE001 - optional engine; pypdf output is the fallback
            geometry = {}

        pages: list[PageContent] = []
        engines: set[str] = {"pypdf"}
        for number in sorted(primary):
            text = primary[number]
            candidate = geometry.get(number)
            if candidate is not None and _score_text(candidate) > _score_text(text) + 0.05:
                text = candidate
                engines.add("pypdfium2")
                page_errors.pop(number, None)
            pages.append(PageContent(number, text, None, self.name))

        meta: dict[str, object] = {"engines": sorted(engines)}
        if page_errors:
            meta["page_errors"] = page_errors
        return ExtractionResult(
            pages=pages,
            method=self.name,
            provider="+".join(sorted(engines)),
            expected_pages=len(ctx.page_filter) if ctx.page_filter is not None else total,
            duration_ms=int((time.monotonic() - started) * 1000),
            meta=meta,
        )
