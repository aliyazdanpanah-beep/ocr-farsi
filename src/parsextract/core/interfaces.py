"""Contracts between the pipeline and its pluggable parts.

The pipeline only knows these protocols; concrete engines (pypdf, Tesseract, OpenAI,
Gemini, ...) are never referenced by name inside pipeline logic.
"""

from __future__ import annotations

from typing import Iterable, Optional, Protocol, runtime_checkable

from parsextract.core.models import (
    ExtractionContext,
    ExtractionResult,
    FileInfo,
    PageImage,
    ValidationReport,
)


@runtime_checkable
class Extractor(Protocol):
    """Native extractor for one family of formats (pdf text layer, docx, xlsx, text)."""

    name: str  # method name, e.g. "native_pdf"
    provider: str  # real engine/library name, e.g. "pypdf"
    supported_formats: frozenset[str]

    def can_handle(self, info: FileInfo) -> bool: ...

    def extract(self, info: FileInfo, ctx: ExtractionContext) -> ExtractionResult: ...


@runtime_checkable
class OCRProvider(Protocol):
    name: str

    def is_available(self) -> bool: ...

    def unavailable_reason(self) -> Optional[str]: ...

    def recognize(
        self, images: Iterable[PageImage], languages: list[str], timeout: float
    ) -> ExtractionResult: ...


@runtime_checkable
class AIProvider(Protocol):
    name: str

    def is_configured(self) -> bool: ...

    def extract(self, info: FileInfo, ctx: ExtractionContext) -> ExtractionResult: ...


@runtime_checkable
class Validator(Protocol):
    def validate(self, result: ExtractionResult, info: FileInfo) -> ValidationReport: ...
