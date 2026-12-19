# Changelog

All notable changes to ParsExtract will be documented in this file.

## [Unreleased]

### Added
- `parsextract process` now also writes a Markdown file next to every JSON file (`report.json` + `report.md`, same folder and naming rules, whichever method extracted the text). It is built from the same data as the JSON and laid out for RAG: YAML front matter, a `# file name` title and `## Page N` / `## Slide N` / `## Sheet: name` sections. Spreadsheets become Markdown tables, text that Markdown would read as structure is escaped, pages without text are left out and listed in `empty_pages`. No new command or option. A document that failed gets no `.md`, and a stale one from an earlier run is removed; a Markdown write error fails that document like a JSON write error does.

### Tests
- Added tests for the Markdown layout, escaping, naming, failure handling and a full run over every input format.

## [1.2.6]

### Fixed
- grow up the wordlist of persian for text-sanity check
- updare all documents into last relese version number
- Fixed pypi commands for installation 

## [1.2.5]

### Fixed
- XLSX extraction no longer loses characters at the end of a row. The row text was built with `" | ".join(row).rstrip(" |")`, which also stripped spaces and pipes that belong to the last cell: `"A|"` became `"A"` and a cell made only of `||` disappeared from `text` / `text_raw`, while `meta.table.grid` still had it. Only whole empty cells at the end of a row are dropped now (reported in discussion #10).

### Tests
- Added regression tests with the reported workbook, a check that every non-empty cell of the table appears in the row text, and a full pipeline run that reads `text_raw` from the output file.

## [1.2.4]

### Fixed
- An OCR engine whose output passed validation is now final. Previously, when it left a few empty pages (allowed by `validation.max_empty_page_ratio`) and another OCR engine was configured behind it, that second engine ran anyway on those pages; for example `parsextract process --bina` ran Tesseract after Bina had already passed validation. Empty pages of the *native* text layer are still offered to OCR, and a rejected, failed or unavailable engine still hands over to the next one.
- fixed cli commands web page just into -help commands

### Tests
- Added regression tests for a chain of two OCR engines: clean pass, pass with empty pages, rejection, error, unavailable engine, partial-page merge and AI fallback, and for native empty pages reaching OCR exactly once.

## [1.1.4] - 2026-12-13

### Added
- Added documentation URL notice to CLI command outputs and all help pages.
- Added terminal color support with `NO_COLOR` and `FORCE_COLOR` handling.
- Added the documentation URL to project metadata in `pyproject.toml`.

## [1.1.1] - 2026-12-12

### Changed
- Renamed the PyPI distribution package from `parsextract` to `ocr-farsi`.
- Updated installation commands to use `pip install ocr-farsi`.
- Kept the Python package name and CLI command as `parsextract`.


## [1.1.0] - 2026-12-12

### Added
- Added `parsextract ai setup`, an interactive wizard that adds one AI endpoint to `.env`: API key (hidden), base URL, model name, API style (`openai` | `gemini`) and an optional provider name, with a masked summary and a confirmation before anything is written.
- The wizard writes the existing `AI_<n>_BASE_URL`, `AI_<n>_API_KEY`, `AI_<n>_MODEL`, `AI_<n>_STYLE` and `AI_<n>_NAME` variables into the next free slot; existing slots, their fallback order, comments and unrelated variables are preserved. `.env` is written atomically with owner-only permissions where supported.
- Optional connection test after saving, reusing the `parsextract doctor` check for the new endpoint only (synthetic image, no document data).
- Added `core/env_file.py` (minimal `.env` editor) and `cli/ai_setup.py` (wizard).
- Documented the wizard in `README.md`, `README.fa.md` and `docs/ai-endpoints.md`.

### Notes
- The wizard needs a terminal; in non-interactive environments it exits with a clear error (code 2). Manual `.env` configuration is unchanged and fully supported.
- No new dependencies. Existing commands and the processing pipeline are unchanged.

---

## [1.0.0] - 2026-12-11

### Added
- Added **Bina 0.4 Microscopy**, an optional Persian OCR engine for printed text, handwriting, and scanned documents.
- Added `parsextract bina download --accept-license` to download the required Bina model files.
- Added `parsextract bina check` to verify model availability and installation status.
- Added `--bina` option to `parsextract process` to enable Bina for a processing run.
- Added configurable Bina settings:
  - `bina_model_dir`
  - `bina_reader`
  - `bina_single`
  - `bina_threads`
- Added `PARSEXTRACT_BINA_DIR` environment variable for custom model storage.
- Added optional installation extra: `pip install parsextract[bina]`.
- Added dedicated Bina documentation in `docs/bina.md`.

### Improved
- Integrated Bina into the existing OCR provider registry and processing pipeline.
- Preserved Tesseract as the default OCR engine.
- Added automatic fallback to Tesseract when Bina is unavailable, fails, times out, or its output is rejected by validation.
- Kept Bina model files separate from the ParsExtract source distribution and package installation.
- Pinned the upstream Bina model revision for reproducible downloads.

### Tests
- Added unit tests for the Bina OCR provider and model management.
- Added integration tests for Bina CLI commands and configuration.
- Extended configuration and initialization tests.

### Important Notes
- Bina is an optional engine and is disabled by default.
- The Bina model is distributed separately and must be downloaded by the user.
- The Bina model is licensed under **CC BY-NC 4.0** and is restricted to non-commercial use.
- Tesseract remains available as the default OCR engine and automatic fallback.

---

## [0.2.0] - 2026-12-10

### Added
- Added PowerPoint (`.pptx`) document text extraction support.
- Added support for additional image formats, including TIFF, WebP, and BMP.
- Added multipage TIFF image processing.
- Added EXIF orientation handling for images.
- Added support for processing 16-bit images.
- Added handling for transparent images and corrupted image inputs.

### Improved
- Improved image preprocessing and format compatibility.
- Improved document input handling across different file types.
- Improved robustness when processing unusual image formats and image modes.

### Tests
- Added test coverage for the newly supported document and image formats.
- Added tests for image orientation, transparency, and corrupted image handling.

---

## [0.1.0] - 2026-12-09

### Added
- Initial public release of ParsExtract.
- Persian and English OCR support.
- PDF and image document processing.
- AI-powered OCR fallback.
- Support for multiple AI providers.
- Configurable AI provider endpoints.
- CLI-based document processing.
- Lexicon learning and coverage analysis.
- Automated test suite.
- GitHub Actions CI workflow.

### Improved
- OCR processing pipeline.
- Text extraction and preprocessing.
- Error handling and provider configuration.
