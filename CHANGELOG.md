# Changelog

All notable changes to ParsExtract will be documented in this file.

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