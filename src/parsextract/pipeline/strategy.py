"""Build the ordered chain of extraction stages for a file."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

from parsextract.core.config import Config
from parsextract.core.interfaces import AIProvider, Extractor, OCRProvider
from parsextract.core.models import ExtractionContext, ExtractionResult, FileInfo, StageKind
from parsextract.extractors.image import IMAGE_FORMATS, load_page_images

OCR_CAPABLE = frozenset({"pdf"}) | IMAGE_FORMATS


@dataclass
class Registry:
    """Everything pluggable the pipeline may use."""

    extractors: list[Extractor] = field(default_factory=list)
    ocr_providers: dict[str, OCRProvider] = field(default_factory=dict)
    ai_providers: dict[str, AIProvider] = field(default_factory=dict)


@dataclass
class Stage:
    method: str  # native_pdf | docx | xlsx | text | ocr | ai
    provider: str  # real engine / library name
    kind: StageKind
    runner: Optional[Callable[[FileInfo, ExtractionContext], ExtractionResult]] = None
    skip_reason: Optional[str] = None

    @property
    def label(self) -> str:
        names = {
            "native_pdf": "Native PDF extraction",
            "docx": "DOCX structured extraction",
            "xlsx": "XLSX sheet extraction",
            "text": "Direct text read",
        }
        if self.kind == StageKind.OCR:
            return f"OCR engine ({self.provider})"
        if self.kind == StageKind.AI:
            return "AI fallback" if self.provider == "-" else f"AI provider ({self.provider})"
        return names.get(self.method, self.method)


def _ocr_runner(provider: OCRProvider, dpi: int):
    def run(info: FileInfo, ctx: ExtractionContext) -> ExtractionResult:
        images = load_page_images(info, ctx, dpi=dpi)  # lazy generator
        return provider.recognize(images, ctx.languages, ctx.timeout)

    return run


def build_chain(info: FileInfo, config: Config, registry: Registry) -> list[Stage]:
    """native extractor -> OCR providers -> AI providers (where the format allows them).

    When ``config.ai.ai_only`` is True, native and OCR stages are skipped and only
    AI providers are used.
    """
    stages: list[Stage] = []

    if not config.ai.ai_only:
        native = next((e for e in registry.extractors if e.can_handle(info)), None)
        if native is not None:
            stages.append(Stage(native.name, native.provider, StageKind.NATIVE, native.extract))

        if info.format not in OCR_CAPABLE:
            return stages

        for name in config.ocr.providers:
            provider = registry.ocr_providers.get(name)
            if provider is None:
                stages.append(Stage("ocr", name, StageKind.OCR, skip_reason="unknown OCR provider"))
            elif not provider.is_available():
                stages.append(
                    Stage(
                        "ocr",
                        name,
                        StageKind.OCR,
                        skip_reason=provider.unavailable_reason() or "OCR engine unavailable",
                    )
                )
            else:
                stages.append(Stage("ocr", name, StageKind.OCR, _ocr_runner(provider, config.ocr.dpi)))

    if not config.ai.enabled:
        stages.append(Stage("ai", "-", StageKind.AI, skip_reason="disabled (enable with --ai or ai.enabled = true)"))
    elif not registry.ai_providers:
        stages.append(
            Stage(
                "ai", "-", StageKind.AI,
                skip_reason="no AI endpoint is configured (set AI_1_BASE_URL, AI_1_API_KEY and AI_1_MODEL in .env)",
            )
        )
    else:
        # Endpoints come from .env; their slot order is the fallback order.
        for name, ai in registry.ai_providers.items():
            if not ai.is_configured():
                stages.append(Stage("ai", name, StageKind.AI, skip_reason="endpoint is incomplete (URL, key or model missing)"))
            else:
                stages.append(Stage("ai", name, StageKind.AI, ai.extract))
    return stages
