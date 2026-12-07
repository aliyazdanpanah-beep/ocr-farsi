"""Learned Persian dictionary: grows from trusted documents, measures the rest."""

from parsextract.lexicon.service import LexiconService
from parsextract.lexicon.store import LexiconError, LexiconStore

__all__ = ["LexiconService", "LexiconStore", "LexiconError"]
