from __future__ import annotations

import sys
from pathlib import Path
from typing import Iterable, Optional

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from parsextract.core.config import Config, load_config  # noqa: E402
from parsextract.core.exceptions import ExtractionError  # noqa: E402
from parsextract.core.models import (  # noqa: E402
    ExtractionContext,
    ExtractionResult,
    FileInfo,
    PageContent,
    PageImage,
)
from parsextract.scanner.file_detection import identify  # noqa: E402


@pytest.fixture
def project(tmp_path: Path) -> Path:
    for name in ("data", "output", "logs"):
        (tmp_path / name).mkdir()
    return tmp_path


@pytest.fixture
def config(project: Path) -> Config:
    # Empty environ => tests never depend on (or leak) the developer's real API keys.
    cfg = load_config(project, environ={})
    cfg.ai.retry_backoff_seconds = 0.0
    return cfg


@pytest.fixture
def info_for(config: Config):
    def _info(path: Path) -> FileInfo:
        return identify(path, config.data_path, config)

    return _info


@pytest.fixture
def ctx(config: Config) -> ExtractionContext:
    return ExtractionContext(
        config=config,
        languages=config.extraction.languages,
        timeout=config.extraction.timeout_seconds,
        page_limit=config.extraction.max_pages,
    )


# ---- fakes ---------------------------------------------------------------------------
class FakeOCR:
    """OCR provider returning scripted text per page; never touches an image."""

    name = "fake-ocr"

    def __init__(self, texts: dict[int, str] | str = "", available: bool = True, error: Optional[Exception] = None):
        self.texts = texts
        self.available = available
        self.error = error
        self.calls: list[list[int]] = []

    def is_available(self) -> bool:
        return self.available

    def unavailable_reason(self) -> Optional[str]:
        return None if self.available else "fake engine not installed"

    def recognize(self, images: Iterable[PageImage], languages, timeout) -> ExtractionResult:
        if self.error:
            raise self.error
        pages = []
        numbers = [i.page_number for i in images]
        self.calls.append(numbers)
        for n in numbers:
            text = self.texts if isinstance(self.texts, str) else self.texts.get(n, "")
            pages.append(PageContent(n, text, None, "ocr"))
        return ExtractionResult(pages=pages, method="ocr", provider="fake-ocr")


class FakeAI:
    name = "fake-ai"

    def __init__(self, text: str = "", configured: bool = True, error: Optional[Exception] = None):
        self.text = text
        self.configured = configured
        self.error = error
        self.calls = 0

    def is_configured(self) -> bool:
        return self.configured

    def extract(self, info: FileInfo, ctx: ExtractionContext) -> ExtractionResult:
        self.calls += 1
        if self.error:
            raise self.error
        count = info.page_count or 1
        numbers = sorted(ctx.page_filter) if ctx.page_filter else list(range(1, count + 1))
        pages = [PageContent(n, self.text, None, "ai") for n in numbers]
        return ExtractionResult(pages=pages, method="ai", provider="fake-ai/model", api_calls=len(pages))


def raising(code: str = "boom", message: str = "failed") -> ExtractionError:
    return ExtractionError(code, message)
