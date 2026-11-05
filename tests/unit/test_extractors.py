import codecs

import pytest

from helpers import EN_SENTENCE, FA_LONG, FA_SENTENCE, make_docx, make_text_pdf, make_xlsx
from parsextract.core.exceptions import ExtractionError
from parsextract.extractors.docx import DocxExtractor
from parsextract.extractors.pdf import NativePDFExtractor, normalize_pdf_text
from parsextract.extractors.text import TextExtractor, decode_bytes
from parsextract.extractors.xlsx import XlsxExtractor


class TestText:
    def test_utf8_persian(self, project, info_for, ctx):
        p = project / "data" / "a.txt"
        p.write_text(FA_LONG, encoding="utf-8")
        r = TextExtractor().extract(info_for(p), ctx)
        assert r.pages[0].text == FA_LONG and r.pages[0].meta["encoding"] == "utf-8"

    def test_utf8_bom(self):
        text, enc = decode_bytes(codecs.BOM_UTF8 + "سلام دنیا".encode("utf-8"))
        assert text == "سلام دنیا" and enc == "utf-8-sig"

    def test_utf16(self):
        text, _ = decode_bytes("سلام دنیا".encode("utf-16"))
        assert text == "سلام دنیا"

    def test_legacy_windows_1256(self):
        # cp1256 has no Persian yeh/keheh, so legacy files used the Arabic forms.
        legacy = FA_LONG.replace("ی", "ي").replace("ک", "ك")
        text, enc = decode_bytes(legacy.encode("cp1256"))
        assert text == legacy, enc

    def test_line_endings_are_normalised(self, project, info_for, ctx):
        p = project / "data" / "crlf.txt"
        p.write_bytes(b"line1\r\nline2\rline3\n")
        assert TextExtractor().extract(info_for(p), ctx).pages[0].text == "line1\nline2\nline3\n"

    def test_binary_content_is_rejected(self, project, info_for, ctx):
        p = project / "data" / "bin.txt"
        p.write_bytes(b"abc\x00def" * 10)
        with pytest.raises(ExtractionError):
            TextExtractor().extract(info_for(p), ctx)


class TestDocx:
    def test_paragraphs_and_tables_in_order(self, project, info_for, ctx):
        p = make_docx(project / "data" / "a.docx", ["پاراگراف اول", "پاراگراف دوم"], [["نام", "سن"], ["علی", "۳۰"]])
        r = DocxExtractor().extract(info_for(p), ctx)
        text = r.pages[0].text
        assert text.index("پاراگراف اول") < text.index("پاراگراف دوم")
        assert "نام | سن" in text and "علی | ۳۰" in text
        tables = r.pages[0].meta["tables"]
        assert len(tables) == 1
        assert tables[0]["rows"] == 2
        assert tables[0]["columns"] == 2
        assert tables[0]["header"] == ["نام", "سن"]
        assert tables[0]["grid"] == [["نام", "سن"], ["علی", "۳۰"]]

    def test_corrupt_docx(self, project, info_for, ctx):
        import zipfile

        p = project / "data" / "bad.docx"
        with zipfile.ZipFile(p, "w") as zf:
            zf.writestr("word/document.xml", "<not-valid")
        with pytest.raises(ExtractionError) as exc:
            DocxExtractor().extract(info_for(p), ctx)
        assert exc.value.code == "corrupt_docx"


class TestXlsx:
    def test_one_page_per_sheet_with_structure(self, project, info_for, ctx):
        p = make_xlsx(project / "data" / "a.xlsx",
                      {"فروش": [["محصول", "تعداد"], ["کتاب", 5], [None, None]], "Other": [["x", 1.0]]})
        r = XlsxExtractor().extract(info_for(p), ctx)
        assert [pg.meta["sheet"] for pg in r.pages] == ["فروش", "Other"]
        first = r.pages[0]
        assert first.text == "محصول | تعداد\nکتاب | 5"
        assert first.meta["rows"] == 2 and first.meta["columns"] == 2
        table = first.meta["table"]
        assert table["header"] == ["محصول", "تعداد"]
        assert table["grid"] == [["محصول", "تعداد"], ["کتاب", "5"]]
        assert r.pages[1].text == "x | 1"  # 1.0 is shown as 1
        assert r.expected_pages == 2


class TestPdf:
    def test_native_extraction_per_page(self, project, info_for, ctx):
        p = make_text_pdf(project / "data" / "a.pdf", [EN_SENTENCE, "Second page text here"])
        r = NativePDFExtractor().extract(info_for(p), ctx)
        assert [pg.page_number for pg in r.pages] == [1, 2]
        assert "English test sentence" in r.pages[0].text
        assert r.expected_pages == 2

    def test_persian_codepoints_survive(self, project, info_for, ctx):
        p = make_text_pdf(project / "data" / "fa.pdf", [FA_SENTENCE])
        text = NativePDFExtractor().extract(info_for(p), ctx).pages[0].text
        assert sum(1 for c in text if "؀" <= c <= "ۿ") > 20

    def test_page_filter(self, project, info_for, ctx):
        p = make_text_pdf(project / "data" / "a.pdf", ["page one text", "page two text", "page three text"])
        ctx.page_filter = frozenset({2})
        r = NativePDFExtractor().extract(info_for(p), ctx)
        assert [pg.page_number for pg in r.pages] == [2] and r.expected_pages == 1

    def test_page_limit(self, project, info_for, ctx):
        p = make_text_pdf(project / "data" / "a.pdf", ["one", "two"])
        ctx.page_limit = 1
        with pytest.raises(ExtractionError) as exc:
            NativePDFExtractor().extract(info_for(p), ctx)
        assert exc.value.code == "too_many_pages"

    def test_scanned_pdf_yields_empty_text(self, project, info_for, ctx):
        from helpers import make_scanned_pdf

        p = make_scanned_pdf(project / "data" / "s.pdf", pages=2)
        r = NativePDFExtractor().extract(info_for(p), ctx)
        assert [pg.text for pg in r.pages] == ["", ""]

    def test_presentation_forms_are_folded_to_base_letters(self):
        # isolated BEH presentation form (U+FE8F) normalises to BEH (U+0628)
        assert normalize_pdf_text("ﺏ") == "ب"
