"""Core data models. This module depends on nothing else in the package."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Optional


class DocState(str, Enum):
    DISCOVERED = "DISCOVERED"
    PROCESSING = "PROCESSING"
    NATIVE_ATTEMPT = "NATIVE_ATTEMPT"
    OCR_FALLBACK = "OCR_FALLBACK"
    AI_FALLBACK = "AI_FALLBACK"
    VALIDATING = "VALIDATING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    UNSUPPORTED = "UNSUPPORTED"


class StageKind(str, Enum):
    NATIVE = "native"
    OCR = "ocr"
    AI = "ai"


class AttemptStatus(str, Enum):
    SUCCESS = "success"
    REJECTED = "rejected"  # extraction worked technically but validation said no
    ERROR = "error"  # technical failure / exception / timeout
    SKIPPED = "skipped"  # stage not runnable (AI disabled, OCR engine missing, ...)


# Problem codes produced by file detection.
PROBLEM_UNSUPPORTED = "unsupported_format"
PROBLEM_EMPTY = "empty_file"
PROBLEM_TOO_LARGE = "file_too_large"
PROBLEM_ENCRYPTED = "encrypted"
PROBLEM_CORRUPT = "corrupt_file"
PROBLEM_OUTSIDE = "path_outside_data_dir"


@dataclass(frozen=True)
class FileInfo:
    path: Path
    relative_path: str  # POSIX style, relative to the data directory
    format: Optional[str]  # pdf, docx, xlsx, txt, md, csv, png, jpg or None
    size: int
    sha256: str
    page_count: Optional[int] = None
    problem: Optional[str] = None  # one of the PROBLEM_* codes
    reason: Optional[str] = None  # human readable explanation of `problem`

    @property
    def filename(self) -> str:
        return self.path.name

    @property
    def is_unsupported(self) -> bool:
        return self.problem == PROBLEM_UNSUPPORTED

    @property
    def is_processable(self) -> bool:
        """Supported format (even if the concrete file is broken or encrypted)."""
        return not self.is_unsupported


@dataclass
class PageContent:
    page_number: int
    text: str
    confidence: Optional[float] = None  # only set when the engine really reports one
    method: Optional[str] = None  # which stage produced this page
    meta: dict[str, Any] = field(default_factory=dict)
    text_raw: Optional[str] = None  # before spacing normalisation; set by the pipeline


@dataclass
class PageImage:
    """A rendered page / image handed to OCR and AI providers. `image` is a PIL image."""

    page_number: int
    image: Any


@dataclass
class ExtractionResult:
    pages: list[PageContent]
    method: str
    provider: str
    expected_pages: Optional[int] = None
    duration_ms: int = 0
    api_calls: int = 0
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def full_text(self) -> str:
        return "\n".join(p.text for p in self.pages)

    @property
    def total_chars(self) -> int:
        return sum(len(p.text.strip()) for p in self.pages)


@dataclass
class ExtractionContext:
    config: Any  # parsextract.core.config.Config (kept Any to avoid a cycle)
    languages: list[str]
    timeout: float
    page_limit: int
    page_filter: Optional[frozenset[int]] = None  # restrict work to these pages
    reporter: Any = None


@dataclass
class CheckResult:
    name: str
    passed: bool
    score: float  # 0..1, internal heuristic only
    detail: str = ""


@dataclass
class ValidationReport:
    passed: bool
    score: float  # internal heuristic; NOT an accuracy figure (see benchmarks/ for CER/WER)
    checks: list[CheckResult] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    bad_pages: list[int] = field(default_factory=list)

    @property
    def failed_checks(self) -> list[str]:
        return [c.name for c in self.checks if not c.passed]


@dataclass
class Attempt:
    method: str
    provider: str
    status: AttemptStatus
    reason: Optional[str] = None
    duration_ms: int = 0
    internal_score: Optional[float] = None
    pages: Optional[int] = None
    api_calls: int = 0


@dataclass
class LexiconReport:
    """Outcome of the lexicon step for one document.

    `evaluated`: the text was compared with the dictionary (`coverage` = known words / words).
    `learned` / `already_learned`: a trusted document (Word, Excel, text, Markdown) fed the
    dictionary. Coverage is lexical validity, NOT accuracy: a wrong word that exists in the
    dictionary counts as known.
    """

    action: str  # evaluated | learned | already_learned
    dictionary_size: int
    tokens: int = 0
    known_tokens: int = 0
    coverage: Optional[float] = None  # 0..1; None when there is nothing to judge
    reliable: bool = False
    note: Optional[str] = None
    new_words: int = 0
    unknown_sample: list[str] = field(default_factory=list)
    pages: list[dict[str, Any]] = field(default_factory=list)
    # Share of all letters that are not Persian (Latin, CJK, Cyrillic, ...). Those words are not part of
    # `coverage`, so a high value next to a high coverage means "fluent Persian plus foreign noise".
    foreign_letter_ratio: Optional[float] = None


@dataclass
class DocumentResult:
    info: FileInfo
    document_id: str
    status: DocState  # COMPLETED | FAILED | UNSUPPORTED
    attempts: list[Attempt] = field(default_factory=list)
    pages: list[PageContent] = field(default_factory=list)
    method: Optional[str] = None  # method of the last (successful) stage
    provider: Optional[str] = None
    kind: Optional[StageKind] = None
    methods_used: list[str] = field(default_factory=list)
    language: Optional[str] = None
    total_pages: int = 0
    duration_ms: int = 0
    errors: list[dict[str, Any]] = field(default_factory=list)
    lexicon: Optional[LexiconReport] = None

    @property
    def succeeded(self) -> bool:
        return self.status == DocState.COMPLETED


@dataclass
class RunSummary:
    total_files: int = 0
    processable: int = 0
    unsupported: int = 0
    success: int = 0
    failed: int = 0
    by_kind: dict[str, int] = field(default_factory=lambda: {"native": 0, "ocr": 0, "ai": 0})
    pages_processed: int = 0
    pages_failed: int = 0
    api_calls: int = 0
    duration_s: float = 0.0
    lexicon_docs: int = 0  # documents compared with the dictionary
    lexicon_tokens: int = 0
    lexicon_known: int = 0
    lexicon_words: int = 0  # dictionary size at the end of the run

    @property
    def lexicon_coverage(self) -> Optional[float]:
        """Word-weighted coverage over every evaluated document; None when nothing was evaluated."""
        return self.lexicon_known / self.lexicon_tokens if self.lexicon_tokens else None

    @property
    def success_rate(self) -> Optional[float]:
        """success / processable; None when nothing was processable."""
        if self.processable == 0:
            return None
        return self.success / self.processable
