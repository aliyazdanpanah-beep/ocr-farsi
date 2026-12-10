# Changelog

All notable changes to ParsExtract will be documented in this file.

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