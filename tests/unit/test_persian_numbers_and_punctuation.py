"""Persian digits and repeated punctuation must survive the `rules` spacing mode untouched.

Regression tests: the block U+0600-06FF also contains digits and Arabic punctuation, so the
period/colon rules used to split "۱۲:۳۰" into "۱۲: ۳۰" and "۳.۵" into "۳. ۵".
"""

from __future__ import annotations

import pytest

from parsextract.normalize.persian import apply_rules


class TestDigitsAreNotLetters:
    @pytest.mark.parametrize(
        "text",
        [
            "ساعت ۱۲:۳۰ شروع شد",
            "مقدار ۳.۵ درصد",
            "تاریخ ۱۴۰۲.۰۵.۱۲",
            "نسبت ٣:٢ در جدول",  # Arabic-Indic digits
            "نسخه 3.5 و ساعت 12:30",  # ASCII digits were already safe
            "مبلغ ۱،۲۵۰،۰۰۰ ریال",  # "،" used as a thousands separator
        ],
    )
    def test_numbers_are_unchanged(self, text):
        assert apply_rules(text) == text

    def test_word_punctuation_is_still_fixed(self):
        assert apply_rules("او گفت:سلام") == "او گفت: سلام"
        assert apply_rules("فایل.سند") == "فایل. سند"
        assert apply_rules("سلام ، دنیا !") == "سلام، دنیا!"

    def test_digits_do_not_trigger_zwnj_rules(self):
        assert apply_rules("می ۱۲") == "می ۱۲"
        assert apply_rules("۵۰ ها") == "۵۰ ها"


class TestRepeatedPunctuation:
    @pytest.mark.parametrize("text", ["نه!!!", "آیا؟؟؟", "واقعا؟!", "(نه!)", "«چرا؟»", "گفت: «بله!»"])
    def test_repeated_or_closed_punctuation_is_not_split(self, text):
        assert apply_rules(text) == text

    def test_space_is_still_added_before_a_word(self):
        assert apply_rules("نه!بله") == "نه! بله"
        assert apply_rules("سلام،دنیا") == "سلام، دنیا"

    def test_suffix_before_punctuation_still_attaches(self):
        assert apply_rules("کتاب ها، و") == "کتاب‌ها، و"

    @pytest.mark.parametrize("text", ["نه!!!", "ساعت ۱۲:۳۰", "مقدار ۳.۵", "کتاب ها، و", "آیا؟؟؟ نه!!!"])
    def test_idempotent(self, text):
        once = apply_rules(text)
        assert apply_rules(once) == once
