"""Per-document state machine with an explicit transition table."""

from __future__ import annotations

from dataclasses import dataclass, field

from parsextract.core.exceptions import InvalidTransition
from parsextract.core.models import DocState, StageKind

S = DocState

_FALLBACK_STATES = {S.NATIVE_ATTEMPT, S.OCR_FALLBACK, S.AI_FALLBACK}

# Any stage may follow any earlier or equal stage (several OCR/AI providers in a row), and a
# technical error skips VALIDATING and goes straight to the next stage or to FAILED.
ALLOWED: dict[DocState, set[DocState]] = {
    S.DISCOVERED: {S.PROCESSING, S.UNSUPPORTED, S.FAILED},
    S.PROCESSING: _FALLBACK_STATES | {S.FAILED},
    S.NATIVE_ATTEMPT: {S.VALIDATING, S.OCR_FALLBACK, S.AI_FALLBACK, S.FAILED},
    S.OCR_FALLBACK: {S.VALIDATING, S.OCR_FALLBACK, S.AI_FALLBACK, S.FAILED},
    S.AI_FALLBACK: {S.VALIDATING, S.AI_FALLBACK, S.FAILED},
    S.VALIDATING: {S.COMPLETED, S.OCR_FALLBACK, S.AI_FALLBACK, S.FAILED},
    S.COMPLETED: set(),
    S.FAILED: set(),
    S.UNSUPPORTED: set(),
}

TERMINAL = {S.COMPLETED, S.FAILED, S.UNSUPPORTED}

_KIND_TO_STATE = {
    StageKind.NATIVE: S.NATIVE_ATTEMPT,
    StageKind.OCR: S.OCR_FALLBACK,
    StageKind.AI: S.AI_FALLBACK,
}


def state_for_kind(kind: StageKind) -> DocState:
    return _KIND_TO_STATE[kind]


@dataclass
class DocumentState:
    current: DocState = S.DISCOVERED
    history: list[tuple[DocState, str]] = field(default_factory=lambda: [(S.DISCOVERED, "")])

    def transition(self, new: DocState, reason: str = "") -> None:
        if new not in ALLOWED[self.current]:
            raise InvalidTransition(f"{self.current.value} -> {new.value} is not allowed")
        self.current = new
        self.history.append((new, reason))

    @property
    def is_terminal(self) -> bool:
        return self.current in TERMINAL
