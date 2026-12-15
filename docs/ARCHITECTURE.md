# ParsExtract Architecture

Version: aligned with package release 1.2.5 (JSON output schema remains 1.1).

This document describes the **current implemented** architecture of ParsExtract. It is not a redesign proposal.

---

## 1. Summary

ParsExtract is a Python CLI tool that scans an input directory (`data/` by default), detects supported files, extracts text through a strategy chain, validates each stage result, and writes one JSON file per processed document to `output/`.

Core behavior:
- per-file isolation (one file failing does not stop the run)
- strategy/fallback chain per format (native → OCR → AI, depending on format/config)
- independent validation after extraction stages
- atomic JSON output
- optional, privacy-sensitive AI fallback (off by default)

---

## 2. Current source layout (actual)

```text
src/parsextract/
  app.py                    # application wiring: run_process(), provider validation, Bina toggle
  __main__.py               # python -m parsextract
  cli/
    commands.py             # argparse CLI (init/process/doctor/bina/ai/report)
    ai_setup.py             # interactive `parsextract ai setup` wizard
    output.py               # terminal output helpers
  core/
    config.py               # TOML + env/.env loading, defaults, validation helpers
    ai_endpoints.py         # AI_<n>_* parsing/validation
    env_file.py             # .env editing helpers (used by ai setup)
    models.py               # FileInfo, PageContent, ExtractionResult, DocumentResult, ...
    interfaces.py           # Extractor/OCRProvider/AIProvider/Validator protocols
    persian_normalizer.py   # low-level Persian normalization utilities
    security.py             # path/URL/key redaction helpers
    exceptions.py
  scanner/
    discovery.py            # file discovery
    file_detection.py       # format detection + metadata
  extractors/
    pdf.py, docx.py, xlsx.py, pptx.py, text.py, image.py
  normalize/
    persian.py              # spacing/normalization modes (off/rules/segment)
    wordlist_fa.py          # built-in Persian word list
  ocr/
    base.py                 # OCR stage adapter
    providers/tesseract.py
    providers/bina.py
    bina_model.py           # Bina model download/check helpers
  ai/
    base.py                 # AI stage adapter
    providers/openai_compat.py
    providers/gemini_provider.py
    doctor.py               # synthetic-image connectivity check
  pipeline/
    orchestrator.py         # per-document processing loop/state transitions
    strategy.py             # strategy chain selection
    fallback.py             # rejection/failure reason mapping
    state.py                # document states
  validation/
    checks.py
    quality.py
  lexicon/
    service.py, store.py, tokens.py, matching.py
  output/
    schemas.py              # schema v1.1 JSON contract + validation
    json_writer.py          # atomic JSON writes
  reporting/
    logger.py, summary.py
```

Tests live in `tests/` (`unit/`, `integration/`, fixtures/helpers).

---

## 3. CLI (implemented)

The CLI is implemented with `argparse` in `src/parsextract/cli/commands.py` (not Typer).

Commands:
- `parsextract init [directory]` — create `data/`, `output/`, `logs/`, `config/`, sample config, `.env.example`; updates `.gitignore`
- `parsextract process [--config ...] [--data-dir ...] [--output-dir ...] [--logs-dir ...] [-v] [--ai|--no-ai|--ai-only] [--bina] [--no-lexicon] [--spacing off|rules|segment]`
- `parsextract doctor [--config ...]` — checks configured AI endpoints with one tiny synthetic image (no document data)
- `parsextract bina download --accept-license [--dir ...] [--config ...]`
- `parsextract bina check [--config ...]`
- `parsextract ai setup` — interactive wizard to append the next `AI_<n>_*` endpoint to `.env`
- `parsextract report [--config ...] [--logs-dir ...]`

There is no `parsextract scan` command in the current CLI.

---

## 4. Processing flow

### 4.1 Run level (`app.run_process`)

1. Load config (`core.config.load_config`) with precedence: CLI overrides > TOML config > env/.env > defaults.
2. Validate OCR provider names and AI setup (when AI is enabled).
3. Discover files and identify format/support status (`scanner/`).
4. Create `Orchestrator`, `QualityValidator`, `JsonWriter`, optional `LexiconService`.
5. If lexicon is enabled, sort processable files so lexicon-learnable native docs are processed first (stable sort).
6. Process each file independently; write one JSON result per file (including failures).
7. Build and save run summary (`logs/last-run.json`) and print final report.

### 4.2 Per-document level (`pipeline.orchestrator.Orchestrator`)

For each supported file:
- build a strategy chain from `pipeline.strategy.Registry`
- execute stages in order
- after a successful extraction result, run validation (`validation.quality.QualityValidator`)
- on reject/failure, record attempt and try next stage (if allowed)
- stop on first accepted stage result

A failed/unsupported file still produces a JSON record with error details.

### 4.3 Supported formats and current chain behavior

Current extractor/OCR/AI composition is defined in `pipeline/strategy.py`:
- `pdf`: native PDF extractor, then OCR stage (for non-textual/remaining cases), then AI stage
- `image`: OCR stage, then AI stage
- `docx`, `xlsx`, `pptx`, `txt`, `md`, `csv`: native extractor only

Notes:
- Mixed PDFs are handled page-aware in the pipeline/orchestrator + native PDF extractor: only pages needing OCR/AI are escalated.
- A document that already passed validation is not sent to AI just because some pages are empty (they may be blank).
- `--ai-only` skips native/OCR and uses AI providers only (and cannot be combined with `--bina`).

---

## 5. Core interfaces and models

Protocols (`core/interfaces.py`):
- `Extractor` (`can_handle`, `extract`)
- `OCRProvider` (`is_available`/availability info, image recognition)
- `AIProvider` (`is_configured`, `extract`)
- `Validator` (`validate`)

Core data models (`core/models.py`) include:
- `FileInfo`, `ExtractionContext`
- `PageContent`, `ExtractionResult`, `ValidationReport`, `Attempt`
- `DocumentResult`, `RunSummary`, `LexiconReport`
- `DocState` (state machine states used by orchestrator/reporting)

The pipeline depends on these abstractions; provider-specific details are behind adapters/registries.

---

## 6. OCR integration

### 6.1 Tesseract
- Provider: `ocr/providers/tesseract.py`
- Registered as `tesseract` in OCR registry
- Default OCR provider (`ocr.providers = ["tesseract"]`)
- Requires system Tesseract binary + language data (`fas` for Persian). Python extra is `ocr-farsi[ocr]`.

### 6.2 Bina (optional)
- Provider: `ocr/providers/bina.py`, model management in `ocr/bina_model.py`
- Optional extra: `ocr-farsi[bina]`
- Model files are downloaded separately (`parsextract bina download --accept-license`) and checked with `parsextract bina check`
- Model is third-party and licensed **CC BY-NC 4.0 (non-commercial use only)**
- `--bina` (or config `ocr.providers` including `bina`) puts Bina first; Tesseract remains fallback
- If Bina is missing/fails/times out/output is rejected, processing falls back through the normal chain

---

## 7. AI integration (optional)

AI is disabled by default.

Configuration:
- Endpoints are declared only via env/.env slots: `AI_<n>_BASE_URL`, `AI_<n>_API_KEY`, `AI_<n>_MODEL`, optional `AI_<n>_STYLE`, `AI_<n>_NAME`
- Slot number defines fallback order
- `AI_<n>_STYLE` supports `openai` (default) and `gemini`
- A local `localhost` endpoint may omit the API key; remote endpoints require a key

Safety/behavior:
- URL validation is enforced (HTTPS required except localhost HTTP)
- keys are redacted from logs/errors
- redirects are not followed by provider clients
- `parsextract doctor` sends a tiny synthetic image only (no document content)
- enabling AI may transmit page/document images to the configured external provider

`parsextract ai setup` is an interactive helper that appends/fills the next available slot in `.env` (or completes the empty template slot). It does not change the processing pipeline.

---

## 8. Validation and normalization

### 8.1 Validation
`validation/quality.py` applies heuristic checks (e.g., minimum chars, empty-page ratio, invalid-char ratio, Persian-ratio/reversal checks depending on config/language). Validation decides whether a stage result is accepted.

### 8.2 Normalization
Persian normalization exists in the codebase (`core/persian_normalizer.py` and `normalize/persian.py`).
Config/CLI expose spacing modes:
- `normalize.spacing = off|rules|segment`
- `--spacing off|rules|segment`

`rules` is the default. Page JSON keeps normalized text in `text` and pre-normalization text in `text_raw` (schema 1.1).

---

## 9. Lexicon (optional, reporting/learning aid)

`lexicon/` implements a local SQLite lexicon used for:
- learning words from trusted native formats (default learn sources: `docx`, `xlsx`, `txt`, `md`; config supports `pdf`/`csv` too)
- reporting lexical coverage / foreign-letter ratio for evaluated documents

Lexicon reporting is heuristic and does **not** auto-correct text and does **not** decide acceptance.

---

## 10. Output, logging, and report

### 10.1 Per-document JSON
- Writer: `output/json_writer.py` (atomic write)
- Schema contract: `output/schemas.py` (`schema_version` 1.1)
- Includes source metadata, extraction attempts, pages, metrics, errors, and optional `lexicon` block

### 10.2 Logs and summary
- Run logs are JSONL files under `logs/`
- Last run summary is saved as `logs/last-run.json`
- `parsextract report` reads and prints the last run summary

---

## 11. Configuration

Primary config file: `config/parsextract.toml` (loaded when present; `--config` can override path).

Sections used by current code include:
- `[paths]` (`data_dir`, `output_dir`, `logs_dir`)
- `[extraction]` (`languages`, `max_file_size_mb`, `max_pages`, `timeout_seconds`)
- `[ocr]` (`providers`, `dpi`, Bina options)
- `[ai]` (`enabled`, limits/retry options, `ai_only`)
- `[validation]` (thresholds)
- `[normalize]` (`spacing`)
- `[lexicon]` (enabled/path/learn_from/min_count/min_words)
- `[logging]` (`level`)

Environment variables (examples): `PARSEXTRACT_DATA_DIR`, `PARSEXTRACT_OUTPUT_DIR`, `PARSEXTRACT_LOGS_DIR`, `PARSEXTRACT_LOG_LEVEL`, `PARSEXTRACT_AI_ENABLED`, `PARSEXTRACT_SPACING`, `PARSEXTRACT_BINA_DIR`, and `AI_<n>_*` endpoint variables.

---

## 12. Known limitations (current)

- Real Persian OCR quality is not benchmarked in-repo (`benchmarks/` dataset/metrics not established).
- Persian PDFs with visual-order text layers can still produce ordering issues; some cases are detected/rejected but not fully reconstructed.
- No parallel processing and no resume/checkpoint execution.
- AI quality depends on the user-configured external model/provider.

---

## 13. Documentation map

- `README.md` / `README.fa.md`: install, quick start, privacy, Tesseract/Bina/AI usage
- `docs/ai-endpoints.md`: AI endpoint configuration and safety rules
- `docs/bina.md`: Bina setup/licensing/limits
- `docs/lexicon-coverage.md`: lexicon behavior and limits
- `docs/persian-spacing.md`: spacing normalization notes/design
- `SECURITY.md`: vulnerability reporting and supported versions
