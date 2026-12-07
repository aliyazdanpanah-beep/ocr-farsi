"""Learned dictionary: tokens, matching, store, service and the coverage figure."""

from __future__ import annotations

import sqlite3
from collections import Counter
from pathlib import Path

import pytest

from helpers import FA_LONG, make_docx
from parsextract.core.config import LexiconConfig, load_config
from parsextract.core.models import DocState, DocumentResult, FileInfo, PageContent, StageKind
from parsextract.lexicon import LexiconService, LexiconStore
from parsextract.lexicon.matching import is_known
from parsextract.lexicon.tokens import ZWNJ, canonical, letter_counts, tokenize
from parsextract.reporting.logger import RecordingReporter

TEXT = "تاریخ ایران و فرهنگ مردم این سرزمین بسیار غنی است"
GARBAGE = "کچباکیونتان سپاکرگام خزآر نوبهت چینه"


def info(fmt: str, sha: str = "a" * 64) -> FileInfo:
    return FileInfo(Path(f"doc.{fmt}"), f"doc.{fmt}", fmt, 1, sha)


def done(*texts: str, kind: StageKind = StageKind.NATIVE) -> DocumentResult:
    result = DocumentResult(info("docx"), "id", DocState.COMPLETED, kind=kind)
    result.pages = [PageContent(i, t) for i, t in enumerate(texts, start=1)]
    return result


@pytest.fixture
def service(tmp_path) -> LexiconService:
    return LexiconService(LexiconConfig(min_words=0), tmp_path / "lex" / "lexicon.sqlite", RecordingReporter())


def learn(service: LexiconService, text: str, fmt: str = "docx", sha: str = "a" * 64, times: int = 2):
    result = done(*([text] * times))
    result.info = info(fmt, sha)
    service.process(result.info, result)
    return result.lexicon


# ---- tokens -------------------------------------------------------------------------------
class TestTokens:
    def test_words_in_order_with_repeats(self):
        assert tokenize("سلام دنیا سلام") == ["سلام", "دنیا", "سلام"]

    def test_digits_latin_and_punctuation_are_not_words(self):
        assert tokenize("سال ۱۴۰۲ و 2024، version 3.5: ok") == ["سال"]

    def test_zwnj_inside_a_word_is_kept(self):
        assert tokenize("می‌شود کتاب‌ها") == [f"می{ZWNJ}شود", f"کتاب{ZWNJ}ها"]

    def test_arabic_letters_and_marks_are_canonical(self):
        assert canonical("كتاب ي") == "کتاب ی"
        assert tokenize("مَدرسه") == ["مدرسه"]  # a short vowel must not split the word
        assert tokenize("كتابي") == ["کتابی"]

    def test_one_letter_tokens_are_dropped(self):
        assert tokenize("و ز من") == ["من"]

    def test_letter_counts_separate_persian_from_other_scripts(self):
        assert letter_counts("سلام abc 123 엔") == (4, 4)

    def test_canonical_is_idempotent(self):
        assert canonical(canonical("كتابِ ي")) == canonical("كتابِ ي")


# ---- matching -----------------------------------------------------------------------------
class TestMatching:
    KNOWN = {"کتاب", "مدرسه", "رفت", "بزرگ", "دوست"}

    def test_exact_match(self):
        assert is_known("کتاب", self.KNOWN)
        assert not is_known("کتابخانه", self.KNOWN)

    @pytest.mark.parametrize("word", ["کتابها", "کتابهای", "کتابی", "کتابم", "بزرگتر", "بزرگترین", "دوستان"])
    def test_one_common_suffix_on_a_known_stem(self, word):
        assert is_known(word, self.KNOWN)

    def test_verbal_prefix(self):
        assert is_known("میرفت", self.KNOWN) and is_known("نمیرفت", self.KNOWN)

    def test_zwnj_parts(self):
        assert is_known(f"کتاب{ZWNJ}ها", self.KNOWN)
        assert is_known(f"می{ZWNJ}رفت", self.KNOWN)
        assert is_known(f"کتاب{ZWNJ}ی{ZWNJ}بزرگ", self.KNOWN | {"ی"})

    def test_affixes_alone_are_not_words(self):
        assert not is_known(f"ها{ZWNJ}ی", self.KNOWN)

    def test_stem_must_be_at_least_three_letters(self):
        assert not is_known("بها", {"ب"}) and not is_known("آی", {"آ"})

    def test_unknown_and_garbled_words(self):
        for word in ("کچباکیونتان", "سپاکرگام", "خزآر"):
            assert not is_known(word, self.KNOWN)


# ---- store --------------------------------------------------------------------------------
class TestStore:
    def test_learn_counts_and_trusts_after_min_count(self, tmp_path):
        store = LexiconStore(tmp_path / "x" / "l.sqlite")
        assert store.learn("k1", "docx", Counter({"سلام": 1, "دنیا": 2}))
        assert store.trusted_words(2) == {"دنیا"} and store.trusted_words(1) == {"سلام", "دنیا"}
        assert store.learn("k2", "md", Counter({"سلام": 1}))
        assert store.trusted_words(2) == {"سلام", "دنیا"}

    def test_the_same_document_is_never_counted_twice(self, tmp_path):
        store = LexiconStore(tmp_path / "l.sqlite")
        assert store.learn("k1", "docx", Counter({"سلام": 1})) is True
        assert store.learn("k1", "docx", Counter({"سلام": 5})) is False
        assert store.has_document("k1") and not store.has_document("k2")
        assert store.trusted_words(2) == set()

    def test_trusted_among_only_returns_the_asked_words(self, tmp_path):
        store = LexiconStore(tmp_path / "l.sqlite")
        store.learn("k1", "docx", Counter({"الف": 3, "ب": 1, "ج": 4}))
        assert store.trusted_among(["الف", "ب", "ناشناس"], 2) == {"الف"}
        many = [f"w{i}" for i in range(1200)] + ["ج"]  # more than one SQL chunk
        assert store.trusted_among(many, 2) == {"ج"}

    def test_dictionary_survives_reopening(self, tmp_path):
        LexiconStore(tmp_path / "l.sqlite").learn("k1", "txt", Counter({"سلام": 3}))
        assert LexiconStore(tmp_path / "l.sqlite").trusted_words(2) == {"سلام"}

    def test_a_failing_learn_leaves_nothing_behind(self, tmp_path):
        store = LexiconStore(tmp_path / "l.sqlite")
        with pytest.raises(Exception):
            store.learn("k1", "docx", Counter({"سلام": "not-a-number"}))  # type: ignore[dict-item]
        assert not store.has_document("k1")  # the document row was rolled back with the words


# ---- service: learning --------------------------------------------------------------------
class TestLearning:
    def test_trusted_native_formats_teach_the_dictionary(self, service):
        report = learn(service, TEXT, "docx")
        assert report.action == "learned" and report.new_words > 0
        assert report.dictionary_size == service.dictionary_size

    def test_words_need_min_count_occurrences(self, tmp_path):
        service = LexiconService(LexiconConfig(min_count=3, min_words=0), tmp_path / "l.sqlite")
        assert learn(service, "نابغه", times=2).new_words == 0  # seen twice only
        assert learn(service, "نابغه", sha="b" * 64, times=1).new_words == 1  # third occurrence

    def test_same_file_twice_is_not_counted_again(self, service):
        first = learn(service, TEXT, sha="c" * 64)
        again = learn(service, TEXT, sha="c" * 64)
        assert again.action == "already_learned" and again.new_words == 0
        assert again.dictionary_size == first.dictionary_size

    @pytest.mark.parametrize("fmt", ["xlsx", "txt", "md"])
    def test_every_default_trusted_format_learns(self, service, fmt):
        assert learn(service, TEXT, fmt).action == "learned"

    def test_native_pdf_is_measured_not_learned_by_default(self, service):
        assert learn(service, TEXT, "pdf").action == "evaluated"

    def test_native_pdf_can_be_made_a_trusted_source(self, tmp_path):
        service = LexiconService(LexiconConfig(learn_from=["pdf"], min_words=0), tmp_path / "l.sqlite")
        assert learn(service, TEXT, "pdf").action == "learned"

    def test_ocr_and_ai_output_is_never_learned(self, service):
        before = service.dictionary_size
        for kind in (StageKind.OCR, StageKind.AI):
            result = done(*([GARBAGE] * 3), kind=kind)
            service.process(info("docx", "d" * 64), result)  # even for a "trusted" format name
            assert result.lexicon.action == "evaluated"
        assert service.dictionary_size == before
        assert not LexiconStore(service.store.path).has_document("d" * 64)


# ---- service: coverage --------------------------------------------------------------------
class TestCoverage:
    def test_text_made_of_known_words_has_full_coverage(self, service):
        learn(service, TEXT)
        result = done(TEXT)
        service.process(info("png"), result)
        assert result.lexicon.coverage == 1.0 and result.lexicon.tokens == len(tokenize(TEXT))

    def test_garbage_lowers_coverage_and_is_listed(self, service):
        learn(service, TEXT)
        result = done(TEXT + " " + GARBAGE)
        service.process(info("png"), result)
        rep = result.lexicon
        assert 0.5 < rep.coverage < 1.0
        assert rep.known_tokens == len(tokenize(TEXT)) and "کچباکیونتان" in rep.unknown_sample

    def test_foreign_scripts_are_reported_separately(self, service):
        learn(service, TEXT)
        result = done(TEXT + " alkylamide vergleich 엔 災害")
        service.process(info("png"), result)
        assert result.lexicon.coverage == 1.0  # foreign words are not Persian words...
        assert result.lexicon.foreign_letter_ratio > 0.2  # ...but they are not hidden either

    def test_pure_persian_has_no_foreign_letters(self, service):
        result = done(TEXT)
        service.process(info("png"), result)
        assert result.lexicon.foreign_letter_ratio == 0.0

    def test_affix_forms_of_known_words_count_as_known(self, service):
        learn(service, "کتاب مدرسه دوست بزرگ " * 3)
        result = done("کتابها مدرسهای دوستان بزرگترین")
        service.process(info("png"), result)
        assert result.lexicon.coverage == 1.0

    def test_per_page_coverage_for_multi_page_documents(self, service):
        learn(service, TEXT)
        result = done(TEXT, GARBAGE)
        service.process(info("pdf"), result)
        pages = result.lexicon.pages
        assert [p["page_number"] for p in pages] == [1, 2]
        assert pages[0]["coverage"] == 1.0 and pages[1]["coverage"] < 0.5

    def test_a_single_page_has_no_page_breakdown(self, service):
        result = done(TEXT)
        service.process(info("png"), result)
        assert result.lexicon.pages == []

    def test_text_without_persian_words_has_no_coverage(self, service):
        result = done("only latin words 123")
        service.process(info("png"), result)
        rep = result.lexicon
        assert rep.coverage is None and not rep.reliable and "no Persian words" in rep.note


class TestReliability:
    def test_small_dictionary_is_flagged(self, tmp_path):
        service = LexiconService(LexiconConfig(min_words=100_000), tmp_path / "l.sqlite")
        result = done(FA_LONG)
        service.process(info("png"), result)
        assert not result.lexicon.reliable and "recommended" in result.lexicon.note

    def test_few_words_are_flagged(self, service):
        result = done("تاریخ ایران")
        service.process(info("png"), result)
        assert not result.lexicon.reliable and "too few" in result.lexicon.note

    def test_enough_words_and_dictionary_is_reliable(self, service):
        result = done(FA_LONG)
        service.process(info("png"), result)
        assert result.lexicon.reliable and result.lexicon.note is None

    def test_built_in_words_make_a_new_project_measurable(self, service):
        assert service.dictionary_size > 500  # the seed list, before anything was learned


# ---- service: robustness and activation ------------------------------------------------
class TestRobustness:
    def test_failed_documents_get_no_report(self, service):
        result = DocumentResult(info("pdf"), "id", DocState.FAILED)
        service.process(info("pdf"), result)
        assert result.lexicon is None

    def test_unusable_dictionary_never_breaks_a_document(self, tmp_path):
        blocker = tmp_path / "lexicon"
        blocker.write_text("a file where the directory should be")
        reporter = RecordingReporter()
        service = LexiconService(LexiconConfig(), blocker / "lexicon.sqlite", reporter)
        for _ in range(3):
            result = done(TEXT)
            service.process(info("png"), result)  # must not raise
            assert result.lexicon is None and result.status == DocState.COMPLETED

    def test_corrupt_database_file_is_survived(self, tmp_path):
        path = tmp_path / "l.sqlite"
        path.write_bytes(b"this is not a sqlite database" * 50)
        service = LexiconService(LexiconConfig(), path, RecordingReporter())
        result = done(TEXT)
        service.process(info("png"), result)
        assert result.lexicon is None

    def test_from_config_respects_enabled_and_language(self, project):
        assert LexiconService.from_config(load_config(project, environ={})) is not None
        off = load_config(project, overrides={"lexicon": {"enabled": False}}, environ={})
        assert LexiconService.from_config(off) is None
        english = load_config(project, overrides={"extraction": {"languages": ["en"]}}, environ={})
        assert LexiconService.from_config(english) is None
        assert LexiconService.from_config(load_config(project, overrides={"extraction": {"languages": ["fa-IR"]}}, environ={}))

    def test_dictionary_file_is_created_inside_the_project(self, project):
        cfg = load_config(project, environ={})
        service = LexiconService.from_config(cfg)
        learn(service, TEXT)
        assert cfg.lexicon_path == project / "lexicon" / "lexicon.sqlite" and cfg.lexicon_path.is_file()
        with sqlite3.connect(cfg.lexicon_path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM documents").fetchone() == (1,)


# ---- config ---------------------------------------------------------------------------------
class TestConfig:
    @pytest.mark.parametrize(
        "section",
        [{"min_count": 0}, {"min_words": -1}, {"learn_from": ["png"]}, {"learn_from": ["docx", "jpg"]}, {"path": " "}],
    )
    def test_invalid_values_are_rejected(self, project, section):
        from parsextract.core.exceptions import ConfigError

        with pytest.raises(ConfigError):
            load_config(project, overrides={"lexicon": section}, environ={})

    def test_defaults(self, project):
        lex = load_config(project, environ={}).lexicon
        assert lex.enabled and lex.learn_from == ["docx", "xlsx", "txt", "md"] and lex.min_count == 2

    def test_learn_from_is_normalised(self, project):
        cfg = load_config(project, overrides={"lexicon": {"learn_from": "DOCX, Md"}}, environ={})
        assert cfg.lexicon.learn_from == ["docx", "md"]


def test_make_docx_helper_still_produces_a_learnable_file(project, config, info_for):
    info_ = info_for(make_docx(project / "data" / "a.docx", [FA_LONG]))
    assert info_.format == "docx"
