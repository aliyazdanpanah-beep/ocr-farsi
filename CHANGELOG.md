# Changelog

All notable changes to ParsExtract will be documented in this file.

## [Unreleased]

### Added
- Optional Bina 0.4 Microscopy OCR engine (`parsextract process --bina`). Non-commercial licence (CC BY-NC 4.0):
  off by default, never bundled, licence notice printed on every use. Tesseract remains the automatic fallback when
  Bina is unavailable, fails, times out, or its output is rejected.
- `parsextract bina download --accept-license` (pinned, ONNX/CPU files only) and `parsextract bina check`.
- `[ocr]` options `bina_model_dir`, `bina_reader`, `bina_single`, `bina_threads`; `PARSEXTRACT_BINA_DIR`; `bina` extra.
- `docs/bina.md`.

### Tests
- Added `tests/unit/test_bina.py` and `tests/integration/test_cli_bina.py`; extended the init/config tests.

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