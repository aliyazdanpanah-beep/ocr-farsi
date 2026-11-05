"""Plain text / Markdown / CSV with encoding detection."""

from __future__ import annotations

import codecs
import time

from charset_normalizer import from_bytes

from parsextract.core.exceptions import ExtractionError
from parsextract.core.models import ExtractionContext, ExtractionResult, FileInfo, PageContent
from parsextract.core.persian_normalizer import normalize_persian
from parsextract.extractors.base import BaseExtractor


def decode_bytes(data: bytes) -> tuple[str, str]:
    """Decode text of unknown encoding. Returns (text, encoding)."""
    if data.startswith(codecs.BOM_UTF8):
        encoding = "utf-8-sig"
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encoding = "utf-16"
    else:
        try:
            return data.decode("utf-8"), "utf-8"
        except UnicodeDecodeError:
            best = from_bytes(data).best()
            if best is None:
                raise ExtractionError("undecodable_text", "could not detect a text encoding") from None
            return str(best), best.encoding
    try:
        return data.decode(encoding), encoding
    except UnicodeDecodeError as exc:
        raise ExtractionError("undecodable_text", f"declared {encoding} but decoding failed") from exc


class TextExtractor(BaseExtractor):
    name = "text"
    provider = "charset-normalizer"
    supported_formats = frozenset({"txt", "md", "csv"})

    def extract(self, info: FileInfo, ctx: ExtractionContext) -> ExtractionResult:
        started = time.monotonic()
        data = info.path.read_bytes()
        text, encoding = decode_bytes(data)
        if "\x00" in text:
            raise ExtractionError("binary_content", "file contains NUL bytes; it is not text")
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        text = normalize_persian(text)
        page = PageContent(1, text, None, self.name, {"encoding": encoding})
        return ExtractionResult(
            pages=[page],
            method=self.name,
            provider=self.provider,
            expected_pages=1,
            duration_ms=int((time.monotonic() - started) * 1000),
        )
