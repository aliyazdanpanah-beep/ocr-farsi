from __future__ import annotations

from parsextract.core.interfaces import Extractor
from parsextract.extractors.docx import DocxExtractor
from parsextract.extractors.pdf import NativePDFExtractor
from parsextract.extractors.pptx import PptxExtractor
from parsextract.extractors.text import TextExtractor
from parsextract.extractors.xlsx import XlsxExtractor


def default_extractors() -> list[Extractor]:
    """Native extractors in lookup order."""
    return [NativePDFExtractor(), DocxExtractor(), XlsxExtractor(), PptxExtractor(), TextExtractor()]
