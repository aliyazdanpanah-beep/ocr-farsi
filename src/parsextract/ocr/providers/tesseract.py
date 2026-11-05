"""Local OCR through the Tesseract binary (needs `fas` language data for Persian)."""

from __future__ import annotations

import shutil
import time
from typing import Iterable, Optional

from parsextract.core.exceptions import ExtractionError
from parsextract.core.models import ExtractionResult, PageContent, PageImage
from parsextract.ocr.base import tesseract_languages


class TesseractProvider:
    name = "tesseract"

    def __init__(self, compute_confidence: bool = False, languages: Optional[list[str]] = None) -> None:
        self.compute_confidence = compute_confidence
        self._configured_languages = languages or ["fa"]
        self._reason: Optional[str] = None
        self._checked = False

    # -- availability -----------------------------------------------------------------
    def _check(self) -> None:
        if self._checked:
            return
        self._checked = True
        if shutil.which("tesseract") is None:
            self._reason = "tesseract binary not found on PATH"
            return
        try:
            import pytesseract
        except ImportError:
            self._reason = "pytesseract is not installed (pip install parsextract[ocr])"
            return
        try:
            installed = set(pytesseract.get_languages(config=""))
        except Exception as exc:  # noqa: BLE001
            self._reason = f"cannot query tesseract languages: {type(exc).__name__}"
            return
        missing = [c for c in tesseract_languages(self._configured_languages) if c not in installed]
        # English is a nicety for mixed documents; any other missing language is fatal.
        missing = [c for c in missing if c != "eng"] or []
        if missing:
            self._reason = "missing tesseract language data: " + ", ".join(missing)

    def is_available(self) -> bool:
        self._check()
        return self._reason is None

    def unavailable_reason(self) -> Optional[str]:
        self._check()
        return self._reason

    # -- recognition ------------------------------------------------------------------
    def recognize(self, images: Iterable[PageImage], languages: list[str], timeout: float) -> ExtractionResult:
        if not self.is_available():
            raise ExtractionError("ocr_unavailable", self._reason or "tesseract unavailable")
        import pytesseract

        codes = tesseract_languages(languages)
        installed = set(pytesseract.get_languages(config=""))
        lang = "+".join(c for c in codes if c in installed) or "+".join(codes)

        started = time.monotonic()
        pages: list[PageContent] = []
        for item in images:
            try:
                text = pytesseract.image_to_string(item.image, lang=lang, timeout=timeout)
                confidence = self._confidence(pytesseract, item.image, lang, timeout) if self.compute_confidence else None
            except RuntimeError as exc:  # pytesseract raises RuntimeError on timeout
                raise ExtractionError("ocr_timeout", f"tesseract timed out on page {item.page_number}") from exc
            except Exception as exc:  # noqa: BLE001
                raise ExtractionError("ocr_failed", f"tesseract failed: {type(exc).__name__}") from exc
            pages.append(PageContent(item.page_number, text.strip(), confidence, "ocr"))
        return ExtractionResult(
            pages=pages,
            method="ocr",
            provider=f"tesseract ({lang})",
            duration_ms=int((time.monotonic() - started) * 1000),
        )

    @staticmethod
    def _confidence(pytesseract, image, lang: str, timeout: float) -> Optional[float]:
        data = pytesseract.image_to_data(image, lang=lang, timeout=timeout, output_type=pytesseract.Output.DICT)
        scores = [
            float(c) for c, t in zip(data["conf"], data["text"]) if str(t).strip() and float(c) >= 0
        ]
        return round(sum(scores) / len(scores) / 100.0, 4) if scores else None
