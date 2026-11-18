"""Rules, idempotence, protected regions, segmentation and PDF geometry."""

from __future__ import annotations

import re
import time

import pytest

from parsextract.core.persian_normalizer import normalize_persian
from parsextract.normalize import normalize_text
from parsextract.normalize.persian import apply_rules, segment_glued_words


def strip_spacing(text: str) -> str:
    return re.sub(r"[\s\u200c]", "", text)


GROUND_TRUTH = [
    ("سلام،دنیا", "سلام، دنیا"),
    ("می شود", "می\u200cشود"),
    ("کتاب ها", "کتاب\u200cها"),
]

SEGMENT_GROUND_TRUTH = [
    ("اینیکمتنآزمایشی", "این یک متن آزمایشی"),
]


def boundary_positions(text: str) -> set[int]:
    """Word-boundary positions counted in non-separator characters."""
    positions: set[int] = set()
    count = 0
    for ch in text:
        if ch in " \t\n\r\u200c":
            positions.add(count)
        else:
            count += 1
    return positions


def boundary_scores(texts, expected) -> tuple[float, float]:
    true_positive = predicted = actual = 0
    for predicted_text, expected_text in zip(texts, expected, strict=True):
        predicted_boundaries = boundary_positions(predicted_text)
        expected_boundaries = boundary_positions(expected_text)
        true_positive += len(predicted_boundaries & expected_boundaries)
        predicted += len(predicted_boundaries)
        actual += len(expected_boundaries)
    precision = true_positive / predicted if predicted else 1.0
    recall = true_positive / actual if actual else 1.0
    return precision, recall


class TestRules:
    @pytest.mark.parametrize(
        "before,after",
        [
            ("علي كتاب", "علی کتاب"),
            ("کـــتاب", "کتاب"),
            ("سلام   دنیا", "سلام دنیا"),
            ("سلام ، دنیا !", "سلام، دنیا!"),
            ("سلام،دنیا", "سلام، دنیا"),
            ("می شود", "می\u200cشود"),
            ("نمی شود", "نمی\u200cشود"),
            ("کتاب ها", "کتاب\u200cها"),
            ("کتاب های من", "کتاب\u200cهای من"),
            ("بزرگ تر", "بزرگ\u200cتر"),
            ("بزرگ ترین", "بزرگ\u200cترین"),
            ("کتاب مان", "کتاب\u200cمان"),
        ],
    )
    def test_positive_cases(self, before, after):
        assert apply_rules(before) == after

    @pytest.mark.parametrize(
        "text",
        [
            "عدد 1.5 است",
            "ساعت 12:30 است",
            "https://example.com/a.b",
            "mail me: a.b@example.com",
            "می\u200cشود",
            "hello   world",
            "```\nمی  شود\n```",
            "نام | می  شود",
            "`mean  while`",
        ],
    )
    def test_negative_cases_are_untouched(self, text):
        assert apply_rules(text) == text

    def test_structured_table_rows_are_normalised_without_touching_pipes(self):
        assert apply_rules("علي | كتاب ها", protect_tables=False) == "علی | کتاب\u200cها"

    @pytest.mark.parametrize("mode", ["off", "rules", "segment"])
    def test_bidi_marks_are_removed_in_every_mode(self, mode):
        text = "کلمات \u200f و \u200e بعضی"
        out = normalize_text(text, mode)
        assert "\u200e" not in out
        assert "\u200f" not in out

    def test_latin_text_is_untouched(self):
        text = "This is English text, with  repeated   spaces and 1.5."
        assert apply_rules(text) == text

    def test_idempotence(self):
        text = "علي ،  كتاب ها می  شود   دنیا"
        once = apply_rules(text)
        assert apply_rules(once) == once

    def test_spacing_only_guarantee(self):
        text = "علي ،  كتاب ها می  شود   دنیا https://a.b/c"
        out = apply_rules(text, letter_mapping=False)
        assert strip_spacing(out) == strip_spacing(text)

    @pytest.mark.parametrize(
        "cases,mode",
        [(GROUND_TRUTH, "rules"), (SEGMENT_GROUND_TRUTH, "segment")],
    )
    def test_ground_truth_word_boundaries_improve(self, cases, mode):
        raw = [before for before, _ in cases]
        expected = [after for _, after in cases]
        before_precision, before_recall = boundary_scores(raw, expected)
        normalised = [normalize_text(text, mode) for text in raw]
        after_precision, after_recall = boundary_scores(normalised, expected)
        assert after_precision >= before_precision
        assert after_recall >= before_recall
        assert after_precision == 1.0 and after_recall == 1.0

    def test_segment_mode_is_idempotent(self):
        text = "اینیکمتنآزمایشی می شود"
        once = normalize_text(text, "segment")
        assert normalize_text(once, "segment") == once

    def test_off_matches_legacy_behaviour(self):
        text = "علي   كتاب می شود 1.5"
        assert normalize_text(text, "off") == normalize_persian(text)

    def test_markdown_pages_protect_tables_while_other_pages_do_not(self):
        from parsextract.core.models import ExtractionResult, PageContent
        from parsextract.normalize import normalize_result

        md = ExtractionResult([PageContent(1, "علي | كتاب ها", None, "text", {"markdown": True})], "text", "x")
        txt = ExtractionResult([PageContent(1, "علي | كتاب ها", None, "text", {"markdown": False})], "text", "x")
        normalize_result(md, "rules")
        normalize_result(txt, "rules")
        assert md.pages[0].text == "علي | كتاب ها"
        assert txt.pages[0].text == "علی | کتاب\u200cها"

    def test_rules_mode_is_fast_on_one_megabyte(self):
        text = "سلام دنیا، این یک متن آزمایشی است. " * 25000
        assert len(text.encode("utf-8")) >= 1_000_000
        started = time.perf_counter()
        apply_rules(text)
        elapsed = time.perf_counter() - started
        assert elapsed < 1.0, f"rules mode took {elapsed:.3f}s for 1 MB"


class TestSegmentation:
    def test_glued_sentence_is_split(self):
        assert segment_glued_words("اینیکمتنآزمایشی") == "این یک متن آزمایشی"

    def test_known_long_word_is_kept(self):
        token = "اینیکمتنآزمایشی"
        assert segment_glued_words(token, words={token}) == token

    def test_no_complete_segmentation_leaves_token_unchanged(self):
        assert segment_glued_words("اینیکمتنآزمایشی", words={"این", "یک"}) == "اینیکمتنآزمایشی"

    @pytest.mark.parametrize(
        "token",
        [
            "متن",
            "اینیکمتنآزمایشی123",
            "اینیکمتنآزمایشیabc",
            "این\u200cیکمتنآزمایشی",
            "https://example.com/اینیکمتنآزمایشی",
        ],
    )
    def test_skipped_tokens(self, token):
        assert segment_glued_words(token) == token

    def test_segment_mode_applies_rules_then_segmentation(self):
        assert normalize_text("اینیکمتنآزمایشی می شود", "segment") == "این یک متن آزمایشی می\u200cشود"


class TestPdfGeometry:
    def test_visual_gap_becomes_a_space(self, tmp_path):
        pdfium = pytest.importorskip("pypdfium2")
        from reportlab.pdfgen import canvas

        from parsextract.extractors.pdf import geometry_text

        path = tmp_path / "gapped.pdf"
        c = canvas.Canvas(str(path))
        c.setFont("Helvetica", 14)
        c.drawString(60, 780, "Hello")
        c.drawString(120, 780, "world")
        c.showPage()
        c.save()

        pdf = pdfium.PdfDocument(str(path))
        try:
            text = geometry_text(pdf[0])
        finally:
            pdf.close()
        assert "Hello world" in text

    def test_persian_visual_gap_becomes_a_space(self, tmp_path):
        pdfium = pytest.importorskip("pypdfium2")
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.pdfgen import canvas

        from helpers import _pick_font
        from parsextract.extractors.pdf import geometry_text

        font_path = _pick_font()
        if font_path is None:
            pytest.skip("no Persian-capable font available")

        path = tmp_path / "persian-gapped.pdf"
        pdfmetrics.registerFont(TTFont("SpacingFont", str(font_path)))
        c = canvas.Canvas(str(path))
        c.setFont("SpacingFont", 14)
        c.drawString(60, 780, "سلام")
        c.drawString(140, 780, "دنیا")
        c.showPage()
        c.save()

        pdf = pdfium.PdfDocument(str(path))
        try:
            text = geometry_text(pdf[0])
        finally:
            pdf.close()
        assert " " in text.strip()
