"""Exception hierarchy. Everything raised on purpose derives from ParsExtractError."""

from __future__ import annotations


class ParsExtractError(Exception):
    """Base class for all ParsExtract errors."""


class ConfigError(ParsExtractError):
    """Invalid or unreadable configuration."""


class SecurityError(ParsExtractError):
    """A path or resource violated a safety rule (e.g. path traversal)."""


class ExtractionError(ParsExtractError):
    """A technical failure inside one extraction stage.

    `code` is a short machine-readable identifier that ends up in the output JSON
    and logs; `message` is human readable and must never contain secrets.
    """

    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        self.message = message or code
        super().__init__(f"{code}: {self.message}")


class InvalidTransition(ParsExtractError):
    """The document state machine was asked to make an illegal move."""
