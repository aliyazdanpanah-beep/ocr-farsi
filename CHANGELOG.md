# Changelog

All notable changes to ParsExtract will be documented in this file.

This project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- PowerPoint (`.pptx`) input: one page per slide, tables, grouped shapes and speaker notes (`meta.notes`).
- TIFF (multi-page), WebP and BMP image input.
- Phone photos are turned upright according to their EXIF orientation.
- `python-pptx` is a new dependency.

### Fixed
- 16-bit greyscale scans are scaled to 8 bit instead of being clipped to black and white.
- Images with transparency (PNG, WebP, TIFF) get a white background instead of black, so dark text stays visible to OCR.
- Decompression bombs and truncated images are reported as clean errors (`image_too_large`, `corrupt_image`).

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

