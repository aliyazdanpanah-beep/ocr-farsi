"""Render pages / load images for OCR and AI providers.

Images have no native text layer, so they go straight to OCR. Scanned PDF pages are
rasterised here as well. Heavy dependencies (Pillow, pypdfium2) are imported lazily.

Supported image formats: PNG, JPEG, TIFF (multi-page: one page per frame), WebP and BMP. Pictures
are normalised to 8-bit RGB: 16-bit greyscale TIFFs are scaled down instead of being clipped, and
transparent areas become white instead of black (black text on a transparent background would
otherwise be invisible to OCR). Phone photos stored sideways with an EXIF rotation flag are turned
upright first, since OCR reads a rotated page as noise.
"""

from __future__ import annotations

from typing import Any, Iterator

from parsextract.core.exceptions import ExtractionError
from parsextract.core.models import ExtractionContext, FileInfo, PageImage

IMAGE_FORMATS = frozenset({"png", "jpg", "tiff", "webp", "bmp"})
_MULTI_PAGE_FORMATS = frozenset({"tiff"})  # other formats: only the first frame is a page
_WIDE_GREY_MODES = frozenset({"I", "I;16", "I;16L", "I;16B", "I;16N"})


def load_page_images(info: FileInfo, ctx: ExtractionContext, dpi: int = 300) -> Iterator[PageImage]:
    """Lazily yield PageImage objects (only for ctx.page_filter pages when it is set)."""
    if info.format in IMAGE_FORMATS:
        yield from _load_images(info, ctx)
    elif info.format == "pdf":
        yield from _render_pdf(info, ctx, dpi)
    else:
        raise ExtractionError("not_renderable", f"cannot render '{info.format}' for OCR")


def _upright(img: Any) -> Any:
    from PIL import ImageOps

    try:
        return ImageOps.exif_transpose(img)
    except Exception:  # noqa: BLE001 - damaged metadata must not cost us the page
        return img


def _to_rgb(img: Any) -> Any:
    from PIL import Image

    if img.mode in _WIDE_GREY_MODES:  # 16-bit data: convert("RGB") would clip it to black/white
        img = img.point(lambda value: value * (1 / 256)).convert("L")
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        flat = Image.new("RGB", rgba.size, (255, 255, 255))
        flat.paste(rgba, mask=rgba.getchannel("A"))
        return flat
    return img.convert("RGB")


def _load_images(info: FileInfo, ctx: ExtractionContext) -> Iterator[PageImage]:
    try:
        from PIL import Image
    except ImportError as exc:
        raise ExtractionError("missing_dependency", "Pillow is required (pip install parsextract[ocr])") from exc
    multi_page = info.format in _MULTI_PAGE_FORMATS
    try:
        with Image.open(info.path) as img:
            total = int(getattr(img, "n_frames", 1)) if multi_page else 1
            if total > ctx.page_limit:
                raise ExtractionError("too_many_pages", f"{total} pages exceeds the limit of {ctx.page_limit}")
            for index in range(total):
                number = index + 1
                if multi_page and ctx.page_filter is not None and number not in ctx.page_filter:
                    continue
                img.seek(index)
                yield PageImage(number, _to_rgb(_upright(img)))
    except Image.DecompressionBombError as exc:
        raise ExtractionError("image_too_large", "image has too many pixels to be processed safely") from exc
    except (OSError, ValueError, SyntaxError, EOFError) as exc:  # truncated, unreadable or unsupported data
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
