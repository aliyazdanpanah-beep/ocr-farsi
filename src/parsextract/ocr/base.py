"""Shared OCR helpers."""

from __future__ import annotations

# ISO-ish language code used in config -> Tesseract traineddata name.
TESSERACT_LANG_MAP = {"fa": "fas", "en": "eng", "ar": "ara"}


def tesseract_languages(languages: list[str]) -> list[str]:
    """Map configured languages to Tesseract codes. Persian docs often contain Latin text, so
    English is added automatically when Persian is requested."""
    codes: list[str] = []
    for lang in languages:
        code = TESSERACT_LANG_MAP.get(lang, lang)
        if code not in codes:
            codes.append(code)
    if "fas" in codes and "eng" not in codes:
        codes.append("eng")
    return codes or ["eng"]
