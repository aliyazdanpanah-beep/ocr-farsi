"""Builders for test documents. Generated on the fly so no binary fixtures live in git."""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

FA_SENTENCE = "این یک متن آزمایشی فارسی برای بررسی استخراج متن از سند است."
FA_LONG = " ".join([FA_SENTENCE] * 4)
EN_SENTENCE = "This is a plain English test sentence for the extractor."

_FONT_CANDIDATES = (
    Path.home() / ".local/share/fonts/Vazirmatn-Regular.ttf",
    Path("/usr/share/fonts/truetype/vazirmatn/Vazirmatn-Regular.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    Path("/usr/share/fonts/noto/NotoSansArabic-Regular.ttf"),
    Path("/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf"),
)


def _pick_font() -> Path | None:
    """Prefer a font that has both Persian and Latin glyphs (Vazirmatn/DejaVu)."""
    return next((p for p in _FONT_CANDIDATES if p.exists()), None)


def _visual_order(line: str) -> str:
    """A right-to-left line as it is laid out on the page: the first letter is the rightmost.

    reportlab draws glyphs left to right, so a Persian line drawn in logical order would be a
    visually reversed PDF (and the extractor, correctly, reads it back reversed). Real PDFs lay
    Persian out right to left, which this models by drawing the reversed string.
    """
    letters = [c for c in line if c.isalpha()]
    persian = sum(1 for c in letters if "\u0600" <= c <= "\u06ff")
    return line[::-1] if letters and persian * 2 > len(letters) else line


def make_text_pdf(path: Path, pages: Sequence[str]) -> Path:
    """PDF with a real text layer, using a Persian-capable font when available."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    font = "Helvetica"
    font_path = _pick_font()
    if font_path is not None:
        pdfmetrics.registerFont(TTFont("PersianTestFont", str(font_path)))
        font = "PersianTestFont"
    c = canvas.Canvas(str(path))
    for text in pages:
        c.setFont(font, 14)
        y = 780
        for line in text.split("\n"):
            c.drawString(60, y, _visual_order(line))
            y -= 24
        c.showPage()
    c.save()
    return path


def make_image(path: Path, text: str = "SCANNED PAGE 123", size=(900, 300)) -> Path:
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(img)
    font_path = _pick_font()
    try:
        font = ImageFont.truetype(str(font_path), 48) if font_path else ImageFont.load_default()
    except OSError:
        font = ImageFont.load_default()
    draw.text((30, 100), text, fill="black", font=font)
    img.save(path)
    return path


def make_scanned_pdf(path: Path, pages: int = 1) -> Path:
    """PDF made only of images: it has no text layer, so native extraction yields nothing."""
    from PIL import Image

    imgs = [Image.new("RGB", (600, 800), "white") for _ in range(pages)]
    imgs[0].save(path, "PDF", save_all=True, append_images=imgs[1:])
    return path


def make_docx(path: Path, paragraphs: Sequence[str], table: Sequence[Sequence[str]] | None = None) -> Path:
    from docx import Document

    doc = Document()
    for p in paragraphs:
        doc.add_paragraph(p)
    if table:
        t = doc.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, value in enumerate(row):
                t.cell(r, c).text = value
    doc.save(str(path))
    return path


def make_xlsx(path: Path, sheets: dict[str, list[list]]) -> Path:
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(row)
    wb.save(str(path))
    return path


def make_pptx(path: Path, slides: Sequence[dict]) -> Path:
    """Presentation built with python-pptx. Each slide dict may have `title`, `body` (list of
    paragraphs), `table` (rows of cells), `group` (text inside a group shape), `notes` and `footer`."""
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    for spec in slides:
        slide = prs.slides.add_slide(prs.slide_layouts[5])  # "Title Only"
        slide.shapes.title.text = spec.get("title", "")
        top = Inches(1.8)
        if spec.get("body"):
            box = slide.shapes.add_textbox(Inches(1), top, Inches(6), Inches(1.5))
            frame = box.text_frame
            frame.text = spec["body"][0]
            for line in spec["body"][1:]:
                frame.add_paragraph().text = line
            top += Inches(1.6)
        if spec.get("table"):
            rows, cols = len(spec["table"]), len(spec["table"][0])
            table = slide.shapes.add_table(rows, cols, Inches(1), top, Inches(6), Inches(1.2)).table
            for r, row in enumerate(spec["table"]):
                for c, value in enumerate(row):
                    table.cell(r, c).text = value
        if spec.get("group"):
            group = slide.shapes.add_group_shape()
            group.shapes.add_textbox(Inches(1), Inches(6), Inches(3), Inches(0.5)).text_frame.text = spec["group"]
        if spec.get("footer"):
            from pptx.oxml.ns import qn
            from lxml import etree

            box = slide.shapes.add_textbox(Inches(1), Inches(7), Inches(3), Inches(0.4))
            box.text_frame.text = spec["footer"]
            nv_pr = box._element.find(qn("p:nvSpPr")).find(qn("p:nvPr"))
            etree.SubElement(nv_pr, qn("p:ph"), type="sldNum", idx="12")  # makes it a slide-number placeholder
        if spec.get("notes"):
            slide.notes_slide.notes_text_frame.text = spec["notes"]
    prs.save(str(path))
    return path
