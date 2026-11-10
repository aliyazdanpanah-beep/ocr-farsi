# Task: Persian word-spacing fix for ParsExtract

Audience: coding agents working on the ParsExtract repo (Python 3.11+, pytest, see `docs/ARCHITECTURE.md`).

## Problem

Extracted Persian text sometimes has glued words ("اینیکمتنآزمایشی" instead of "این یک متن آزمایشی")
and wrong half-spaces ("میشود" instead of "می‌شود"). Typed PDFs are affected too, not only OCR.
Most likely cause for typed PDFs: the gap between words is empty space in the page layout, not a
space character, so a text-layer reader that ignores geometry drops it.

## Hard constraints

- **No AI/LLM in this layer.** It must be fast, deterministic and work offline.
- No heavy new dependencies. Any bundled data file needs a verified, compatible license.
- Business logic goes in the core, not in `cli/`. Follow the existing module layout.
- Never modify input files. Keep all existing tests green.
- Do not touch table structure (`|` separators, Markdown tables, `meta.tables`) or XLSX cell values.

## Option

```toml
[normalize]
spacing = "rules"        # off | rules | segment
```

- `off`: nothing changes (current behaviour).
- `rules` (proposed default): steps 1 and 2 below.
- `segment`: steps 1, 2 and 3.
- CLI override: `parsextract process --spacing off|rules|segment`.
- Priority as everywhere: CLI > config file > environment > default.

## Step 1: geometry-based spacing (native PDF extractor, `extractors/pdf.py`)

Insert a space between two consecutive characters on the same line when their horizontal gap is
larger than a threshold relative to font size or average glyph width (start around 0.15-0.25 of
font size, then tune on real samples). Use character-level positions, not just the flat text string.

Known pitfall, do not assume anything: on a Chromium-generated Persian PDF, `pypdf` kept spaces
and logical order but garbled digits and table cells; `pypdfium2` gave correct digits but reversed
some words; `pdfplumber` returned visual order. The right engine may differ per PDF.
Preferred approach: let the native stage try more than one engine and keep the output that the
existing quality validation scores best. Verify on real files before choosing.

## Step 2: rule-based normalisation (new module, e.g. `src/parsextract/normalize/persian.py`)

Pure functions on strings, each independently switchable and idempotent:

1. Arabic to Persian letters: `ي`→`ی`, `ك`→`ک`.
2. Remove tatweel (`ـ`).
3. Collapse repeated spaces; remove spaces before `، ؛ : ؟ ! .` and ensure one space after
   (do not break numbers such as `1.5`, times, URLs, e-mail addresses).
4. Half-space (ZWNJ, U+200C): join the verb prefixes `می` and `نمی` to the following verb
   (`می شود` → `می‌شود`); attach plural/comparative suffixes `ها`, `های`, `تر`, `ترین` and
   possessive suffixes to the preceding word (`کتاب ها` → `کتاب‌ها`).
   Keep the rule list conservative; every rule needs positive and negative tests.
5. Leave digits as they are (Persian vs Latin digits is a separate, optional feature).

Do not touch Latin text, code blocks, URLs or Markdown syntax.

## Step 3: dictionary segmentation (only when `spacing = "segment"`)

Only for tokens that look glued (e.g. unusually long letter-only Persian tokens; skip tokens with
digits, Latin letters, ZWNJ or URLs). Use min-cost (Viterbi-style) segmentation over a Persian
word-frequency list held in memory. If no segmentation is found where every piece is a known word,
leave the token unchanged. Known risk: proper names and rare compounds, so this step stays opt-in.
Choose and license-check the frequency list before bundling it; document its source.

## Output contract

- Keep the original text: each page keeps `text_raw` (before normalisation) next to `text`.
- Additive schema change: bump `schema_version` to `1.1`, update `output/schemas.py`
  (`to_json_dict` and `validate_output_dict`) and the docs.
- Apply normalisation after extraction and before validation, for native, OCR and AI output of
  PDF/image pages and for md/txt/docx paragraph text.

## Tests (pytest, no network)

- Table of before/after pairs per rule, plus negative cases that must not change.
- **Idempotence:** `f(f(x)) == f(x)`.
- **Spacing-only guarantee:** with letter-mapping disabled, removing all whitespace and ZWNJ from
  input and output must give identical strings.
- Latin text, URLs, numbers, Markdown tables and code blocks are untouched.
- Performance guard: about 1 MB of text processed in a small fraction of a second in `rules` mode.
- Fixtures for geometry: generate Persian PDFs on the fly (Playwright/Chromium is available in dev
  environments) instead of committing binaries.
- A small ground-truth set to report word-boundary precision/recall before and after.

## Acceptance criteria

1. `spacing = off` output is identical to today's.
2. On the sample PDFs with glued words, `rules` visibly fixes spacing and `text_raw` is preserved.
3. Digits, tables and Latin text are unchanged.
4. Processing time overhead in `rules` mode is negligible compared to extraction.
5. All tests pass, including the new ones.

## Open questions for the maintainer

- Real sample PDFs (or snippets) with glued words, needed to tune the gap threshold.
- Which Persian word-frequency list to use and under which license.
