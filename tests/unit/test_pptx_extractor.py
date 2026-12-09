"""PPTX: one page per slide, tables, groups, notes, skipped footers and error handling."""

import json
import sys

import pytest

from conftest import raising  # noqa: F401  (keeps the shared fixtures importable)
from helpers import FA_LONG, FA_SENTENCE, make_pptx
from parsextract.app import run_process
from parsextract.core.config import load_config
from parsextract.core.exceptions import ConfigError, ExtractionError
from parsextract.extractors import default_extractors
from parsextract.extractors.pptx import PptxExtractor
from parsextract.output.schemas import validate_output_dict
from parsextract.pipeline.strategy import Registry


def extract(path, info_for, ctx):
    return PptxExtractor().extract(info_for(path), ctx)


def deck(project, slides, name="deck.pptx"):
    return make_pptx(project / "data" / name, slides)


def test_each_slide_is_a_page_in_order(project, info_for, ctx):
    path = deck(project, [{"title": "اسلاید اول", "body": [FA_SENTENCE, "خط دوم"]}, {"title": "اسلاید دوم"}])
    result = extract(path, info_for, ctx)
    assert (result.method, result.provider, result.expected_pages) == ("pptx", "python-pptx", 2)
    assert [p.page_number for p in result.pages] == [1, 2]
    assert result.pages[0].text.splitlines() == ["اسلاید اول", FA_SENTENCE, "خط دوم"]
    assert result.pages[1].text == "اسلاید دوم"
    assert all(p.confidence is None and p.method == "pptx" for p in result.pages)


def test_tables_keep_their_structure_and_appear_as_rows(project, info_for, ctx):
    path = deck(project, [{"title": "گزارش", "table": [["نام", "مبلغ"], ["علی", "۱۰۰"], ["رضا", "۲۰۰"]]}])
    page = extract(path, info_for, ctx).pages[0]
    assert "نام | مبلغ" in page.text and "علی | ۱۰۰" in page.text
    (table,) = page.meta["tables"]
    assert (table["rows"], table["columns"], table["header"]) == (3, 2, ["نام", "مبلغ"])
    assert table["data"] == [["علی", "۱۰۰"], ["رضا", "۲۰۰"]] and page.meta["table_count"] == 1


def test_text_inside_a_group_is_read(project, info_for, ctx):
    page = extract(deck(project, [{"title": "t", "group": "متن داخل گروه"}]), info_for, ctx).pages[0]
    assert "متن داخل گروه" in page.text


def test_speaker_notes_are_in_meta_not_in_the_slide_text(project, info_for, ctx):
    page = extract(deck(project, [{"title": "عنوان", "notes": "یادداشت سخنران"}]), info_for, ctx).pages[0]
    assert page.meta["notes"] == "یادداشت سخنران" and "یادداشت" not in page.text


def test_slide_number_placeholder_is_skipped(project, info_for, ctx):
    page = extract(deck(project, [{"title": "عنوان", "footer": "17"}]), info_for, ctx).pages[0]
    assert page.text == "عنوان"


def test_blank_paragraphs_are_dropped_and_soft_breaks_become_newlines(project, info_for, ctx):
    page = extract(deck(project, [{"title": "t", "body": ["الف\vب", "", "   ", "ج"]}]), info_for, ctx).pages[0]
    assert page.text.splitlines() == ["t", "الف", "ب", "ج"]


def test_a_slide_without_text_is_an_empty_page_not_an_error(project, info_for, ctx):
    result = extract(deck(project, [{"title": ""}, {"title": "متن"}]), info_for, ctx)
    assert [p.text for p in result.pages] == ["", "متن"]


def test_too_many_slides_are_refused(project, info_for, ctx):
    ctx.page_limit = 2
    with pytest.raises(ExtractionError) as exc:
        extract(deck(project, [{"title": str(n)} for n in range(3)]), info_for, ctx)
    assert exc.value.code == "too_many_pages"


def test_a_damaged_presentation_is_a_clean_error(project, info_for, ctx):
    import zipfile

    path = project / "data" / "broken.pptx"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("ppt/presentation.xml", "<x/>")  # detected as pptx, but not a usable presentation
    with pytest.raises(ExtractionError) as exc:
        extract(path, info_for, ctx)
    assert exc.value.code == "corrupt_pptx"


def test_missing_dependency_is_reported(project, info_for, ctx, monkeypatch):
    path = deck(project, [{"title": "t"}])
    info = info_for(path)
    monkeypatch.setitem(sys.modules, "pptx", None)
    with pytest.raises(ExtractionError) as exc:
        PptxExtractor().extract(info, ctx)
    assert exc.value.code == "missing_dependency"


def test_pptx_can_be_chosen_for_lexicon_learning(tmp_path):
    cfg = load_config(tmp_path, overrides={"lexicon": {"learn_from": ["docx", "pptx"]}}, environ={})
    assert cfg.lexicon.learn_from == ["docx", "pptx"]
    assert "pptx" not in load_config(tmp_path, environ={}).lexicon.learn_from  # not learned unless asked
    with pytest.raises(ConfigError):
        load_config(tmp_path, overrides={"lexicon": {"learn_from": ["tiff"]}}, environ={})


def test_pptx_through_the_whole_pipeline(project, config):
    deck(project, [{"title": "طرح", "body": [FA_LONG]}, {"title": "جدول", "table": [["الف", "ب"], ["۱", "۲"]]}])
    config.ocr.providers = []
    summary, _ = run_process(config, registry=Registry(default_extractors(), {}, {}))
    assert (summary.success, summary.failed) == (1, 0) and summary.by_kind["native"] == 1
    data = json.loads((config.output_path / "deck.json").read_text(encoding="utf-8"))
    validate_output_dict(data)
    assert data["source"]["format"] == "pptx" and data["extraction"]["method"] == "pptx"
    assert [p["page_number"] for p in data["content"]["pages"]] == [1, 2]
    assert data["metrics"]["total_pages"] == 2
