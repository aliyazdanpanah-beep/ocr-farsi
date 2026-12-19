"""The Markdown copy written next to every JSON file: layout, escaping, naming and failure handling."""

import json

import pytest

from conftest import FakeAI, FakeOCR, raising
from helpers import FA_LONG, make_docx, make_pptx, make_scanned_pdf, make_text_pdf, make_xlsx
from parsextract import __version__
from parsextract.app import run_process
from parsextract.core.models import DocState, FileInfo
from parsextract.extractors import default_extractors
from parsextract.output import markdown_writer
from parsextract.output.json_writer import plan_output_names
from parsextract.output.markdown_writer import MarkdownWriter, render_markdown
from parsextract.output.schemas import to_json_dict
from parsextract.pipeline.strategy import Registry


def doc(fmt="pdf", pages=(), filename="report.pdf", total=None, language="fa", **extra):
    """A result dictionary as to_json_dict makes it, reduced to what the renderer reads."""
    pages = [
        {"page_number": n, "text": text, "text_raw": text, "confidence": None, "method": "ocr", "meta": meta}
        for n, (text, meta) in enumerate(pages, start=1)
    ]
    data = {
        "document_id": "doc-1",
        "source": {"filename": filename, "relative_path": f"dir/{filename}", "format": fmt, "sha256": "ab" * 32},
        "language": language,
        "extraction": {"method": "ocr", "provider": "tesseract"},
        "content": {"pages": pages},
        "metrics": {"total_pages": total or len(pages)},
    }
    data.update(extra)
    return data


def split(md):
    """(front matter as a dict, body). Every front matter value must parse as JSON (which is valid YAML)."""
    assert md.startswith("---\n")
    head, body = md[4:].split("\n---\n", 1)
    return {k: json.loads(v) for k, v in (line.split(": ", 1) for line in head.splitlines())}, body


class TestLayout:
    def test_front_matter_title_and_page_sections(self):
        md = render_markdown(doc("pdf", [(FA_LONG, None), ("متن دوم سند", None)]))
        front, body = split(md)
        assert front == {
            "source": "report.pdf", "path": "dir/report.pdf", "format": "pdf", "sha256": "ab" * 32, "document_id": "doc-1",
            "language": "fa", "extraction_method": "ocr", "extraction_provider": "tesseract", "pages": 2,
            "generator": f"parsextract {__version__}",
        }
        assert body == f"\n# report.pdf\n\n## Page 1\n\n{FA_LONG}\n\n## Page 2\n\nمتن دوم سند\n"
        assert md.endswith("\n") and not md.endswith("\n\n") and "\r" not in md

    def test_pages_without_text_are_left_out_and_listed(self):
        front, body = split(render_markdown(doc("pdf", [("اول", None), ("  \n", None), ("سوم", None)])))
        assert front["empty_pages"] == [2] and front["pages"] == 3
        assert "## Page 1" in body and "## Page 3" in body and "## Page 2" not in body

    def test_no_empty_pages_key_when_nothing_is_empty(self):
        assert "empty_pages" not in split(render_markdown(doc("pdf", [("اول", None)])))[0]

    def test_a_document_without_any_text_still_renders_valid_front_matter(self):
        front, body = split(render_markdown(doc("pdf", [("", None)])))
        assert front["empty_pages"] == [1] and body.strip() == "# report.pdf"

    @pytest.mark.parametrize("fmt", ["png", "jpg", "tiff", "webp", "bmp"])
    def test_images_are_pages(self, fmt):
        assert "## Page 1" in render_markdown(doc(fmt, [("متن تصویر", None)]))

    def test_slides(self):
        body = split(render_markdown(doc("pptx", [("اسلاید اول", None), ("اسلاید دوم", None)], filename="d.pptx")))[1]
        assert "## Slide 1\n\nاسلاید اول" in body and "## Slide 2\n\nاسلاید دوم" in body

    @pytest.mark.parametrize("fmt", ["docx", "txt", "csv"])
    def test_single_flow_formats_have_no_page_headings(self, fmt):
        body = split(render_markdown(doc(fmt, [("پاراگراف اول\n\nپاراگراف دوم", None)], filename=f"a.{fmt}")))[1]
        assert body == f"\n# a.{fmt}\n\nپاراگراف اول\n\nپاراگراف دوم\n"

    def test_language_is_omitted_when_unknown(self):
        assert "language" not in split(render_markdown(doc("pdf", [("x", None)], language=None)))[0]

    def test_the_normalized_text_is_used_not_the_raw_text(self):
        data = doc("pdf", [("متن نرمال", None)])
        data["content"]["pages"][0]["text_raw"] = "متن   خام"
        out = render_markdown(data)
        assert "متن نرمال" in out and "خام" not in out

    def test_rendering_is_deterministic(self):
        data = doc("pdf", [(FA_LONG, None)])
        assert render_markdown(data) == render_markdown(data)


class TestSpreadsheets:
    def sheet(self, name, grid):
        return ("", {"sheet": name, "table": {"header": grid[0] if grid else [], "data": grid[1:], "grid": grid}})

    def test_a_sheet_is_a_table_under_its_name(self):
        body = split(render_markdown(doc("xlsx", [self.sheet("فروش", [["محصول", "تعداد"], ["کتاب", "5"]])], filename="a.xlsx")))[1]
        assert "## Sheet: فروش\n\n| محصول | تعداد |\n| --- | --- |\n| کتاب | 5 |" in body

    def test_pipes_and_line_breaks_in_cells_cannot_break_the_table(self):
        grid = [["a|b", "c"], ["x\ny", "||"]]
        body = split(render_markdown(doc("xlsx", [self.sheet("S", grid)], filename="a.xlsx")))[1]
        assert "| a\\|b | c |" in body and "| x<br>y | \\|\\| |" in body

    def test_short_rows_are_padded_and_empty_cells_kept(self):
        body = split(render_markdown(doc("xlsx", [self.sheet("S", [["a", "b", "c"], ["1"], ["", "2", ""]])], filename="a.xlsx")))[1]
        assert "| 1 |  |  |" in body and "|  | 2 |  |" in body and body.count("\n| --- |") == 1

    def test_sheet_names_cannot_inject_markdown(self):
        body = split(render_markdown(doc("xlsx", [self.sheet("*S* [1] <b>", [["h"], ["v"]])], filename="a.xlsx")))[1]
        assert "## Sheet: \\*S\\* \\[1\\] \\<b\\>" in body

    def test_an_empty_sheet_is_left_out_and_listed(self):
        empty = ("", {"sheet": "Empty", "table": {"header": [], "data": [], "grid": []}})
        front, body = split(render_markdown(doc("xlsx", [self.sheet("S", [["h"], ["v"]]), empty], filename="a.xlsx")))
        assert front["empty_pages"] == [2] and "Sheet: Empty" not in body


class TestEscaping:
    def body(self, text, fmt="pdf", meta=None):
        out = split(render_markdown(doc(fmt, [(text, meta)])))[1]
        prefix = "\n# report.pdf\n\n" + ("## Page 1\n\n" if fmt == "pdf" else "")
        assert out.startswith(prefix)
        return out[len(prefix):].rstrip("\n")

    def test_lines_that_markdown_would_read_as_structure_become_text(self):
        text = "\n".join(["# عنوان کاذب", "---", "===", "```", "~~~", "<div>", "* * *", "___", "-"])
        assert self.body(text).split("\n") == ["\\# عنوان کاذب", "\\---", "\\===", "\\```", "\\~~~", "\\<div>", "\\* * *", "\\___", "\\-"]

    def test_ordinary_lines_are_not_touched(self):
        text = "\n".join(["#hashtag", "- مورد", "1. یک", "a --- b", "متن با # وسط", "> نقل", "    # indented four spaces", "|a|b|"])
        assert self.body(text) == text

    def test_indentation_before_a_structural_line_is_kept(self):
        assert self.body("  # x") == "  \\# x"

    def test_a_source_markdown_file_keeps_its_own_structure(self):
        text = "# عنوان\n\n---\n\n- مورد\n\n```python\ncode\n```"
        out = split(render_markdown(doc("md", [(text, {"markdown": True})], filename="n.md")))[1]
        assert out == f"\n# n.md\n\n{text}\n"

    def test_a_txt_file_that_looks_like_markdown_is_protected(self):
        assert self.body("# not a title", fmt="txt", meta={"markdown": False}).startswith("\\# not")


class TestFrontMatterSafety:
    def test_hostile_file_names_stay_valid_values_and_headings(self):
        name = 'we"ird\\na\nme: *x* [y]\u2028.pdf'
        md = render_markdown(doc("pdf", [("x", None)], filename=name))
        front, body = split(md)
        assert front["source"] == name  # round-trips through JSON/YAML quoting
        assert "\u2028" not in md.split("\n---\n")[0]
        title = body.split("\n")[1]
        assert title.startswith("# ") and "\n" not in title and "\\*x\\*" in title and "\\[y\\]" in title


class TestNaming:
    def info(self, rel):
        return FileInfo(path=None, relative_path=rel, format="txt", size=1, sha256="x")

    def test_same_plan_as_the_json_files_with_a_different_suffix(self):
        infos = [self.info("a/report.pdf"), self.info("a/report.docx"), self.info("b/other.txt")]
        assert plan_output_names(infos) == {
            "a/report.pdf": "a/report.pdf.json", "a/report.docx": "a/report.docx.json", "b/other.txt": "b/other.json",
        }
        assert plan_output_names(infos, ".md") == {
            "a/report.pdf": "a/report.pdf.md", "a/report.docx": "a/report.docx.md", "b/other.txt": "b/other.md",
        }


# ------------------------------------------------------------------------------------ the run
def registry(ocr=None, ai=None):
    return Registry(
        default_extractors(), {"fake-ocr": ocr} if ocr else {}, {"fake-ai": ai} if ai else {}
    )


def read_json(config, name):
    return json.loads((config.output_path / name).read_text(encoding="utf-8"))


def read_md(config, name):
    return (config.output_path / name).read_text(encoding="utf-8")


class TestRun:
    def populate(self, project):
        data = project / "data"
        (data / "note.txt").write_text(FA_LONG, encoding="utf-8")
        make_docx(data / "letter.docx", [FA_LONG])
        make_xlsx(data / "sheet.xlsx", {"فروش": [[FA_LONG, "A|"], ["کتاب", 5]]})
        make_text_pdf(data / "text.pdf", [FA_LONG, FA_LONG])
        make_scanned_pdf(data / "scan.pdf", pages=2)
        make_pptx(data / "deck.pptx", [{"title": "طرح", "body": [FA_LONG]}])

    def test_every_json_has_a_markdown_copy_made_from_the_same_data(self, project, config):
        self.populate(project)
        config.ocr.providers = ["fake-ocr"]
        summary, results = run_process(config, registry=registry(FakeOCR(FA_LONG)))
        assert (summary.success, summary.failed) == (6, 0)
        jsons = sorted(p.stem for p in config.output_path.glob("*.json"))
        assert jsons == sorted(p.stem for p in config.output_path.glob("*.md")) and len(jsons) == 6
        for result in results:
            name = markdown_writer.MarkdownWriter(config.output_path, [result.info]).path_for(result.info).name
            assert read_md(config, name) == render_markdown(to_json_dict(result))
        assert "## Page 2" in read_md(config, "scan.md") and "## Slide 1" in read_md(config, "deck.md")
        assert read_md(config, "sheet.md").split("\n")[-3:-1] == ["| --- | --- |", "| کتاب | 5 |"]
        assert "A\\|" in read_md(config, "sheet.md")
        assert "##" not in read_md(config, "letter.md") and "##" not in read_md(config, "note.md")

    @pytest.mark.parametrize("method", ["native_pdf", "ocr", "ai"])
    def test_whatever_method_extracted_the_text(self, project, config, method):
        if method == "native_pdf":
            make_text_pdf(project / "data" / "d.pdf", [FA_LONG])
            reg = registry()
        else:
            make_scanned_pdf(project / "data" / "d.pdf", pages=1)
            config.ai.enabled = method == "ai"
            config.ocr.providers = ["fake-ocr"]
            reg = registry(FakeOCR(FA_LONG if method == "ocr" else ""), FakeAI(FA_LONG))
        run_process(config, registry=reg)
        front, body = split(read_md(config, "d.md"))
        assert front["extraction_method"] == read_json(config, "d.json")["extraction"]["method"]
        text = read_json(config, "d.json")["content"]["pages"][0]["text"].strip()
        assert front["extraction_method"] in {"native_pdf", "ocr", "ai"} and text in body

    def test_a_failed_document_gets_no_markdown(self, project, config):
        (project / "data" / "bad.txt").write_bytes(b"binary\x00content")
        (project / "data" / "good.txt").write_text(FA_LONG, encoding="utf-8")
        summary, _ = run_process(config, registry=registry())
        assert (summary.success, summary.failed) == (1, 1)
        assert read_json(config, "bad.json")["status"] == "failed"
        assert not (config.output_path / "bad.md").exists() and (config.output_path / "good.md").exists()

    def test_a_document_that_starts_failing_does_not_leave_a_stale_markdown(self, project, config):
        path = project / "data" / "a.txt"
        path.write_text(FA_LONG, encoding="utf-8")
        run_process(config, registry=registry())
        assert (config.output_path / "a.md").exists()
        path.write_bytes(b"binary\x00content")
        run_process(config, registry=registry())
        assert read_json(config, "a.json")["status"] == "failed" and not (config.output_path / "a.md").exists()

    def test_a_markdown_write_error_fails_that_document_only(self, project, config, monkeypatch):
        (project / "data" / "a.txt").write_text(FA_LONG, encoding="utf-8")
        (project / "data" / "b.txt").write_text(FA_LONG, encoding="utf-8")
        real = MarkdownWriter.write

        def flaky(self, result):
            if result.info.filename == "a.txt":
                raise OSError("disk full")
            return real(self, result)

        monkeypatch.setattr(MarkdownWriter, "write", flaky)
        summary, results = run_process(config, registry=registry())
        assert (summary.success, summary.failed) == (1, 1)
        failed = next(r for r in results if r.status == DocState.FAILED)
        assert failed.errors[0]["code"] == "markdown_write_failed" and "disk full" in failed.errors[0]["message"]
        assert (config.output_path / "a.json").exists() and (config.output_path / "b.md").exists()

    def test_no_temporary_files_are_left_behind(self, project, config):
        self.populate(project)
        config.ocr.providers = ["fake-ocr"]
        run_process(config, registry=registry(FakeOCR(FA_LONG)))
        assert not [p for p in config.output_path.rglob("*") if p.name.endswith(".tmp")]

    def test_a_path_outside_the_output_folder_is_refused(self, tmp_path):
        writer = MarkdownWriter(tmp_path / "out", [])
        info = FileInfo(path=None, relative_path="../escape.txt", format="txt", size=1, sha256="x")
        from parsextract.core.exceptions import SecurityError
        from parsextract.core.models import DocumentResult

        with pytest.raises(SecurityError):
            writer.write(DocumentResult(info=info, document_id="d", status=DocState.COMPLETED))


def test_the_process_command_writes_both_files(tmp_path, monkeypatch, capsys):
    from parsextract.cli.commands import EXIT_OK, main

    monkeypatch.chdir(tmp_path)
    main(["init"])
    (tmp_path / "data" / "note.txt").write_text(FA_LONG, encoding="utf-8")
    assert main(["process"]) == EXIT_OK
    assert (tmp_path / "output" / "note.json").exists()
    front, body = split((tmp_path / "output" / "note.md").read_text(encoding="utf-8"))
    assert front["source"] == "note.txt" and FA_LONG in body
