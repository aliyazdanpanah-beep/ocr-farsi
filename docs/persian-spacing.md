# Persian spacing normalization

This document describes the Persian spacing/normalization behavior implemented in ParsExtract (v1.1.x).

## Modes

Configured by `[normalize] spacing` in config or `--spacing` on the CLI:

- `off`: legacy behavior (basic Persian character normalization only; no spacing/half-space rule pass from `normalize.persian`)
- `rules` (default): deterministic rule-based normalization
- `segment`: `rules` plus opt-in dictionary-based segmentation for glued Persian tokens

Priority: CLI > config file > environment (`PARSEXTRACT_SPACING`) > default.

## What `rules` does (implemented)

Implemented in `src/parsextract/normalize/persian.py` (deterministic, offline, no AI):

- Arabic/Persian character normalization used by the rules pass (e.g. `ي/ك` handling in normalization pipeline)
- Removes tatweel and invisible bidi marks in the rules pass
- Collapses repeated spaces
- Fixes punctuation spacing around Persian punctuation (`، ؛ : ؟ ! .`) with guards for numbers/URLs/identifiers
- Applies conservative ZWNJ (half-space) rules for prefixes/suffixes such as `می/نمی` and common suffixes (`ها`, `های`, `تر`, `ترین`, possessive suffixes) with conservative exceptions

The normalizer avoids protected regions (URLs, emails, code/inline code fences/identifiers; table-line protection is configurable in code paths).

## What `segment` does (implemented, opt-in)

- Runs `rules` first
- Then segments unusually long, letter-only Persian tokens using a min-cost segmentation over the built-in word list (`src/parsextract/normalize/wordlist_fa.py`)
- If a token cannot be fully segmented into known words, it is left unchanged
- Tokens containing digits/Latin/ZWNJ or protected contexts are not segmented

Because it is dictionary-based, `segment` may miss proper names/rare compounds; it remains opt-in.

## Output contract

- JSON schema version is `1.1` (`output/schemas.py`)
- Each page keeps:
  - `text`: normalized text (according to configured mode)
  - `text_raw`: pre-normalization text (or original text when unavailable)

## Where it is applied

Normalization is applied in the extraction pipeline/orchestrator before validation, including native, OCR and AI page outputs and native text-bearing document paths (e.g. TXT/MD/DOCX/PPTX text extraction flow) as implemented in v1.1.0.

## Limitations / notes

- `rules` is conservative by design; it does not solve every spacing problem.
- `segment` quality depends on the built-in word list and can leave ambiguous glued tokens unchanged.
- Real-world PDF text-layer issues (e.g. missing spaces due to layout geometry) may still require extractor/OCR fallback depending on the file.
- This is not AI-based rewriting and does not perform semantic correction.
