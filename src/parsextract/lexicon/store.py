"""SQLite persistence for the learned dictionary.

One row per word with its total number of occurrences and the number of documents it was seen
in, plus one row per learned document (keyed by the file's SHA-256, so re-processing the same
file never counts its words twice). Each document is learned in a single transaction.
"""

from __future__ import annotations

import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

SCHEMA = """
CREATE TABLE IF NOT EXISTS words (
    word  TEXT PRIMARY KEY,
    count INTEGER NOT NULL,
    docs  INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS documents (
    doc_key    TEXT PRIMARY KEY,
    source     TEXT NOT NULL,
    tokens     INTEGER NOT NULL,
    learned_at TEXT NOT NULL
);
"""
_CHUNK = 500  # stays far below SQLite's variable limit


class LexiconError(Exception):
    """The dictionary file could not be read or written."""


class LexiconStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def _connect(self) -> sqlite3.Connection:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self.path, timeout=30)
            conn.executescript(SCHEMA)
            return conn
        except (sqlite3.Error, OSError) as exc:
            raise LexiconError(f"cannot open dictionary {self.path}: {exc}") from exc

    def trusted_words(self, min_count: int) -> set[str]:
        """Words seen at least `min_count` times in trusted documents."""
        try:
            with closing(self._connect()) as conn:
                return {w for (w,) in conn.execute("SELECT word FROM words WHERE count >= ?", (min_count,))}
        except sqlite3.Error as exc:
            raise LexiconError(f"cannot read dictionary: {exc}") from exc

    def trusted_among(self, words: Iterable[str], min_count: int) -> set[str]:
        """The subset of `words` that is trusted (used to update the in-memory set cheaply)."""
        pool = list(words)
        found: set[str] = set()
        try:
            with closing(self._connect()) as conn:
                for start in range(0, len(pool), _CHUNK):
                    chunk = pool[start:start + _CHUNK]
                    marks = ",".join("?" * len(chunk))
                    rows = conn.execute(
                        f"SELECT word FROM words WHERE count >= ? AND word IN ({marks})", (min_count, *chunk)
                    )
                    found.update(w for (w,) in rows)
        except sqlite3.Error as exc:
            raise LexiconError(f"cannot read dictionary: {exc}") from exc
        return found

    def has_document(self, doc_key: str) -> bool:
        try:
            with closing(self._connect()) as conn:
                return conn.execute("SELECT 1 FROM documents WHERE doc_key = ?", (doc_key,)).fetchone() is not None
        except sqlite3.Error as exc:
            raise LexiconError(f"cannot read dictionary: {exc}") from exc

    def learn(self, doc_key: str, source: str, counts: Counter) -> bool:
        """Add one document's words atomically. False when this document was learned before."""
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            with closing(self._connect()) as conn:
                with conn:  # one transaction: all rows or none
                    if conn.execute("SELECT 1 FROM documents WHERE doc_key = ?", (doc_key,)).fetchone():
                        return False
                    conn.execute(
                        "INSERT INTO documents (doc_key, source, tokens, learned_at) VALUES (?, ?, ?, ?)",
                        (doc_key, source, sum(counts.values()), stamp),
                    )
                    conn.executemany(
                        "INSERT INTO words (word, count, docs) VALUES (?, ?, 1) "
                        "ON CONFLICT(word) DO UPDATE SET count = count + excluded.count, docs = docs + 1",
                        counts.items(),
                    )
            return True
        except sqlite3.Error as exc:
            raise LexiconError(f"cannot update dictionary: {exc}") from exc
