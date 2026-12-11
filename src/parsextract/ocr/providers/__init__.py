from __future__ import annotations

from typing import Callable

from parsextract.core.config import Config
from parsextract.core.interfaces import OCRProvider
from parsextract.ocr.providers.bina import BinaProvider
from parsextract.ocr.providers.tesseract import TesseractProvider

# name -> factory(config). New engines (EasyOCR, PaddleOCR, ...) register here.
OCR_REGISTRY: dict[str, Callable[[Config], OCRProvider]] = {
    "tesseract": lambda cfg: TesseractProvider(
        compute_confidence=cfg.ocr.compute_confidence, languages=cfg.extraction.languages
    ),
    "bina": lambda cfg: BinaProvider(
        model_dir=cfg.bina_model_path,
        reader=cfg.ocr.bina_reader,
        single=cfg.ocr.bina_single,
        threads=cfg.ocr.bina_threads,
        compute_confidence=cfg.ocr.compute_confidence,
    ),
}

DEFAULT_OCR = "tesseract"


def build_ocr_providers(config: Config) -> dict[str, OCRProvider]:
    return {name: OCR_REGISTRY[name](config) for name in config.ocr.providers if name in OCR_REGISTRY}


def bina_first(providers: list[str]) -> list[str]:
    """Provider order for `--bina`: Bina first, then the configured engines, and always Tesseract
    last so a failed or rejected Bina run falls back to the system default."""
    order = ["bina"] + [p for p in providers if p != "bina"]
    if DEFAULT_OCR not in order:
        order.append(DEFAULT_OCR)
    return order
