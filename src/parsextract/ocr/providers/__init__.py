from __future__ import annotations

from typing import Callable

from parsextract.core.config import Config
from parsextract.core.interfaces import OCRProvider
from parsextract.ocr.providers.tesseract import TesseractProvider

# name -> factory(config). New engines (EasyOCR, PaddleOCR, ...) register here.
OCR_REGISTRY: dict[str, Callable[[Config], OCRProvider]] = {
    "tesseract": lambda cfg: TesseractProvider(
        compute_confidence=cfg.ocr.compute_confidence, languages=cfg.extraction.languages
    ),
}


def build_ocr_providers(config: Config) -> dict[str, OCRProvider]:
    return {name: OCR_REGISTRY[name](config) for name in config.ocr.providers if name in OCR_REGISTRY}
