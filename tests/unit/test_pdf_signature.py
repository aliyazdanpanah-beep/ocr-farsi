"""A text file that merely mentions "%PDF-" is text, not a corrupt PDF."""

from __future__ import annotations

from helpers import FA_SENTENCE, make_text_pdf


def test_text_file_mentioning_the_pdf_marker_stays_text(project, info_for):
    path = project / "data" / "notes.txt"
    path.write_text(f"{FA_SENTENCE}\nقالب %PDF-1.7 با این خط شروع می‌شود.\n", encoding="utf-8")
    info = info_for(path)
    assert info.format == "txt" and info.problem is None


def test_markdown_and_csv_mentioning_the_marker_are_not_pdfs(project, info_for):
    for name in ("a.md", "b.csv"):
        path = project / "data" / name
        path.write_text("header %PDF- inside\n1,2\n", encoding="utf-8")
        assert info_for(path).format != "pdf"


def test_real_pdf_is_still_detected(project, info_for):
    info = info_for(make_text_pdf(project / "data" / "a.pdf", ["hello world"]))
    assert info.format == "pdf" and info.problem is None and info.page_count == 1


def test_pdf_with_leading_junk_is_tolerated_when_named_pdf(project, info_for):
    source = make_text_pdf(project / "data" / "src.pdf", ["hello world"]).read_bytes()
    path = project / "data" / "junk.pdf"
    path.write_bytes(b"\r\n  junk before header\r\n" + source)
    info = info_for(path)
    assert info.format == "pdf"


def test_same_leading_junk_is_not_a_pdf_when_named_txt(project, info_for):
    source = make_text_pdf(project / "data" / "src.pdf", ["hello world"]).read_bytes()
    path = project / "data" / "junk.txt"
    path.write_bytes(b"plain text first\n" + source[:300])
    assert info_for(path).format != "pdf"
