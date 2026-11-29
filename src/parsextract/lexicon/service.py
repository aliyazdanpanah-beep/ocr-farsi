"""The lexicon step of the pipeline: learn from trusted documents, measure everything else.

* A Word/Excel/text/Markdown document that was read natively teaches the dictionary: its words
  are counted and become "known" once seen `min_count` times. The same file (same SHA-256) is
  never counted twice.
* Any other completed document (scanned PDF, image, AI output, native PDF) is compared with the
  dictionary and gets a coverage figure: the share of its Persian words that are known.

The figure is measured on the text exactly as it was extracted. Nothing is ever corrected
automatically, so a low number points at a problem instead of hiding it.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Optional

from parsextract.core.config import Config, LexiconConfig
from parsextract.core.models import DocState, DocumentResult, FileInfo, LexiconReport, StageKind
from parsextract.lexicon.matching import is_known
from parsextract.lexicon.store import LexiconError, LexiconStore
from parsextract.lexicon.tokens import canonical, letter_counts, tokenize
from parsextract.normalize.wordlist_fa import WORDS
from parsextract.reporting.logger import Reporter

MIN_TOKENS = 20  # fewer words than this give a coverage figure that jumps around too much
SAMPLE_SIZE = 10

# Built-in words are always known, so a brand-new project is not judged against an empty dictionary.
_SEED: frozenset[str] = frozenset(canonical(w) for w in WORDS)


class LexiconService:
    def __init__(self, config: LexiconConfig, path: Path, reporter: Optional[Reporter] = None) -> None:
        self.config = config
        self.store = LexiconStore(path)
        self.reporter = reporter or Reporter()
        self._known: Optional[set[str]] = None  # seed + trusted learned words, loaded lazily
        self._broken = False

    @classmethod
    def from_config(cls, config: Config, reporter: Optional[Reporter] = None) -> Optional["LexiconService"]:
        """None when the feature is off or Persian is not an expected language."""
        persian = any(str(lang).lower().startswith(("fa", "per")) for lang in config.extraction.languages)
        if not config.lexicon.enabled or not persian:
            return None
        return cls(config.lexicon, config.lexicon_path, reporter)

    # -- helpers ----------------------------------------------------------------------
    def is_learnable(self, info: FileInfo) -> bool:
        return info.format in self.config.learn_from

    def _known_words(self) -> set[str]:
        if self._known is None:
            self._known = set(_SEED) | self.store.trusted_words(self.config.min_count)
        return self._known

    @property
    def dictionary_size(self) -> int:
        return len(self._known_words())

    # -- pipeline entry point -----------------------------------------------------------
    def process(self, info: FileInfo, result: DocumentResult) -> None:
        """Attach a LexiconReport to a completed document. Never raises."""
        if self._broken or result.status != DocState.COMPLETED:
            return
        try:
            pages = [(p.page_number, p.text) for p in result.pages]
            if self.is_learnable(info) and result.kind == StageKind.NATIVE:
                result.lexicon = self._learn(info, pages)
            else:
                result.lexicon = self._evaluate(pages)
        except LexiconError as exc:
            self._broken = True  # one warning per run, not one per document
            self.reporter.warning(f"Lexicon disabled for this run: {exc}", event="lexicon_error")
        except Exception as exc:  # noqa: BLE001 - a statistic must never fail a document
            self.reporter.warning(f"Lexicon step skipped: {type(exc).__name__}: {exc}", event="lexicon_error")

    # -- learning -----------------------------------------------------------------------
    def _learn(self, info: FileInfo, pages: list[tuple[int, str]]) -> LexiconReport:
        counts: Counter[str] = Counter()
        for _, text in pages:
            counts.update(tokenize(text))
        known = self._known_words()
        learned_now = self.store.learn(info.sha256, info.format, counts)
        if not learned_now:
            return LexiconReport("already_learned", len(known), tokens=sum(counts.values()))
        newly = self.store.trusted_among(counts.keys(), self.config.min_count) - known
        known |= newly
        return LexiconReport("learned", len(known), tokens=sum(counts.values()), new_words=len(newly))

    # -- measuring ----------------------------------------------------------------------
    def _evaluate(self, pages: list[tuple[int, str]]) -> LexiconReport:
        known = self._known_words()
        verdicts: dict[str, bool] = {}  # words repeat a lot; decide each one once
        unknown: Counter[str] = Counter()
        page_rows: list[dict] = []
        total = hits = persian_letters = other_letters = 0
        for number, text in pages:
            fa, other = letter_counts(text)
            persian_letters += fa
            other_letters += other
            tokens = tokenize(text)
            page_hits = 0
            for token in tokens:
                ok = verdicts.get(token)
                if ok is None:
                    ok = verdicts[token] = is_known(token, known)
                if ok:
                    page_hits += 1
                else:
                    unknown[token] += 1
            total += len(tokens)
            hits += page_hits
            if tokens:
                page_rows.append({"page_number": number, "tokens": len(tokens),
                                  "coverage": round(page_hits / len(tokens), 4)})
        reliable, note = self._reliability(len(known), total)
        letters = persian_letters + other_letters
        return LexiconReport(
            "evaluated", len(known), tokens=total, known_tokens=hits,
            coverage=round(hits / total, 4) if total else None, reliable=reliable, note=note,
            unknown_sample=[w for w, _ in unknown.most_common(SAMPLE_SIZE)],
            pages=page_rows if len(page_rows) > 1 else [],
            foreign_letter_ratio=round(other_letters / letters, 4) if letters else None,
        )

    def _reliability(self, dictionary_size: int, tokens: int) -> tuple[bool, Optional[str]]:
        if tokens == 0:
            return False, "no Persian words found in the text"
        problems = []
        if dictionary_size < self.config.min_words:
            problems.append(
                f"the dictionary has {dictionary_size:,} words (at least {self.config.min_words:,} are "
                "recommended; process more Word/Excel/text/Markdown files first)"
            )
        if tokens < MIN_TOKENS:
            problems.append(f"only {tokens} words, too few for a stable percentage")
        if problems:
            return False, "low reliability: " + "; ".join(problems)
        return True, None
