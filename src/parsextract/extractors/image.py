"""Render pages / load images for OCR and AI providers.

Images have no native text layer, so they go straight to OCR. Scanned PDF pages are
rasterised here as well. Heavy dependencies (Pillow, pypdfium2) are imported lazily.
"""

from __future__ import annotations

from typing import Iterator

from parsextract.core.exceptions import ExtractionError
from parsextract.core.models import ExtractionContext, FileInfo, PageImage

IMAGE_FORMATS = frozenset({"png", "jpg"})


def load_page_images(info: FileInfo, ctx: ExtractionContext, dpi: int = 300) -> Iterator[PageImage]:
    """Lazily yield PageImage objects (only for ctx.page_filter pages when it is set)."""
    if info.format in IMAGE_FORMATS:
        yield from _load_single_image(info)
    elif info.format == "pdf":
        yield from _render_pdf(info, ctx, dpi)
    else:
        raise ExtractionError("not_renderable", f"cannot render '{info.format}' for OCR")


def _load_single_image(info: FileInfo) -> Iterator[PageImage]:
    try:
        from PIL import Image
    except ImportError as exc:
        raise ExtractionError("missing_dependency", "Pillow is required (pip install parsextract[ocr])") from exc
    try:
        with Image.open(info.path) as img:
            yield PageImage(1, img.convert("RGB"))
    except OSError as exc:
        raise ExtractionError("corrupt_image", f"cannot open image: {type(exc).__name__}") from exc


def _render_pdf(info: FileInfo, ctx: ExtractionContext, dpi: int) -> Iterator[PageImage]:
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:
        raise ExtractionError(
            "missing_dependency", "pypdfium2 is required to render PDF pages (pip install parsextract[ocr])"
        ) from exc
    try:
        pdf = pdfium.PdfDocument(str(info.path))
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError("corrupt_pdf", f"cannot render PDF: {type(exc).__name__}") from exc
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
                bitmap = page.render(scale=dpi / 72)
                yield PageImage(number, bitmap.to_pil().convert("RGB"))
            finally:
                page.close()
    finally:
        pdf.close()
