"""Identify a file by signature and structure, not just by extension."""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path
from typing import Optional

from parsextract.core.config import Config
from parsextract.core.exceptions import SecurityError
from parsextract.core.models import (
    PROBLEM_CORRUPT,
    PROBLEM_EMPTY,
    PROBLEM_ENCRYPTED,
    PROBLEM_OUTSIDE,
    PROBLEM_TOO_LARGE,
    PROBLEM_UNSUPPORTED,
    FileInfo,
)
from parsextract.core.security import ensure_within

SUPPORTED_FORMATS = frozenset({"pdf", "docx", "xlsx", "txt", "md", "csv", "png", "jpg", "tiff", "webp", "bmp"})

_TEXT_EXT = {".txt": "txt", ".md": "md", ".markdown": "md", ".csv": "csv"}
_BINARY_EXT = {
    ".pdf": "pdf", ".docx": "docx", ".xlsx": "xlsx",
    ".png": "png", ".jpg": "jpg", ".jpeg": "jpg",
    ".tif": "tiff", ".tiff": "tiff", ".webp": "webp", ".bmp": "bmp",
}

_OLE2 = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_PNG = b"\x89PNG\r\n\x1a\n"
_TIFF = (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+")  # classic and BigTIFF, both byte orders
_BMP_DIB_SIZES = frozenset({12, 40, 52, 56, 64, 108, 124})  # the DIB header that must follow "BM"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _info(path: Path, rel: str, size: int, sha: str, fmt: Optional[str], **kw) -> FileInfo:
    return FileInfo(path=path, relative_path=rel, format=fmt, size=size, sha256=sha, **kw)


def _is_bmp(head: bytes) -> bool:
    """"BM" alone is only two letters, so a text file starting with them must not match: the DIB
    header size that follows has to be one of the known values."""
    return head[:2] == b"BM" and len(head) >= 18 and int.from_bytes(head[14:18], "little") in _BMP_DIB_SIZES


def _tiff_page_count(path: Path) -> Optional[int]:
    """Number of pages (frames) of a TIFF; None when Pillow is missing or cannot tell.

    Pillow is an optional dependency, so identification must work without it. A TIFF that Pillow
    cannot read is not rejected here: the loader reports it as a corrupt image when OCR needs it.
    """
    try:
        from PIL import Image

        with Image.open(path) as img:
            return int(getattr(img, "n_frames", 1))
    except Exception:  # noqa: BLE001 - any failure just means "unknown"
        return None


def _has_pdf_signature(head: bytes, ext: str) -> bool:
    """`%PDF-` must open the file. PDF readers tolerate up to 1 KiB of junk before it, but that
    leniency is only granted to files that claim to be PDFs: a .txt that merely mentions
    "%PDF-" in its first lines is text, not a corrupt PDF."""
    return head.startswith(b"%PDF-") or (ext == ".pdf" and b"%PDF-" in head[:1024])


def identify(path: Path, data_dir: Path, config: Config) -> FileInfo:
    """Build a FileInfo. Never raises for bad input; problems are recorded on the result."""
    try:
        rel = path.relative_to(data_dir).as_posix()
    except ValueError:
        rel = path.name

    try:
        ensure_within(data_dir, path)
    except SecurityError as exc:
        return _info(path, rel, 0, "", None, problem=PROBLEM_OUTSIDE, reason=str(exc))

    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            head = fh.read(2048)
        sha = sha256_file(path)
    except OSError as exc:
        return _info(path, rel, 0, "", None, problem=PROBLEM_CORRUPT, reason=f"cannot read file: {exc.strerror or exc}")

    ext = path.suffix.lower()
    claimed = _BINARY_EXT.get(ext) or _TEXT_EXT.get(ext)

    if size == 0:
        return _info(path, rel, size, sha, claimed, problem=PROBLEM_EMPTY, reason="file is empty")
    max_bytes = config.extraction.max_file_size_mb * 1024 * 1024
    if size > max_bytes:
        return _info(
            path, rel, size, sha, claimed,
            problem=PROBLEM_TOO_LARGE,
            reason=f"file is {size / 1024 / 1024:.1f} MB, limit is {config.extraction.max_file_size_mb} MB",
        )

    # ---- signature based detection -------------------------------------------------
    if _has_pdf_signature(head, ext):
        return _identify_pdf(path, rel, size, sha)
    if head.startswith(_PNG):
        return _info(path, rel, size, sha, "png")
    if head.startswith(b"\xff\xd8\xff"):
        return _info(path, rel, size, sha, "jpg")
    if head.startswith(_TIFF):
        return _info(path, rel, size, sha, "tiff", page_count=_tiff_page_count(path))
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return _info(path, rel, size, sha, "webp")
    if _is_bmp(head):
        return _info(path, rel, size, sha, "bmp")
    if head.startswith(b"PK\x03\x04"):
        return _identify_zip(path, rel, size, sha, ext)
    if head.startswith(_OLE2):
        if ext in {".docx", ".xlsx"}:
            return _info(path, rel, size, sha, _BINARY_EXT[ext], problem=PROBLEM_ENCRYPTED,
                         reason="OOXML file is a legacy/encrypted OLE container (password-protected?)")
        return _info(path, rel, size, sha, None, problem=PROBLEM_UNSUPPORTED,
                     reason="legacy binary Office format (.doc/.xls/.ppt) is not supported yet")

    # ---- no known signature: decide by extension -----------------------------------
    if ext in _TEXT_EXT:
        if b"\x00" in head and not head.startswith((b"\xff\xfe", b"\xfe\xff")):
            return _info(path, rel, size, sha, _TEXT_EXT[ext], problem=PROBLEM_CORRUPT,
                         reason=f"extension is '{ext}' but content looks binary")
        return _info(path, rel, size, sha, _TEXT_EXT[ext])
    if ext in _BINARY_EXT:
        return _info(path, rel, size, sha, _BINARY_EXT[ext], problem=PROBLEM_CORRUPT,
                     reason=f"extension is '{ext}' but the file signature does not match")
    label = ext or "(no extension)"
    return _info(path, rel, size, sha, None, problem=PROBLEM_UNSUPPORTED,
                 reason=f"unsupported file type {label}")


def _identify_pdf(path: Path, rel: str, size: int, sha: str) -> FileInfo:
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        if reader.is_encrypted:
            try:
                ok = reader.decrypt("")
            except Exception:  # noqa: BLE001 - pypdf raises various errors for bad crypto
                ok = 0
            if not ok:
                return _info(path, rel, size, sha, "pdf", problem=PROBLEM_ENCRYPTED,
                             reason="PDF is password-protected")
        pages = len(reader.pages)
    except Exception as exc:  # noqa: BLE001 - any parser failure means unreadable file
        return _info(path, rel, size, sha, "pdf", problem=PROBLEM_CORRUPT,
                     reason=f"PDF cannot be parsed: {type(exc).__name__}")
    return _info(path, rel, size, sha, "pdf", page_count=pages)


def _identify_zip(path: Path, rel: str, size: int, sha: str, ext: str) -> FileInfo:
    try:
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
    except zipfile.BadZipFile:
        if ext in {".docx", ".xlsx"}:
            return _info(path, rel, size, sha, _BINARY_EXT[ext], problem=PROBLEM_CORRUPT,
                         reason="file is a damaged ZIP/OOXML container")
        return _info(path, rel, size, sha, None, problem=PROBLEM_UNSUPPORTED, reason="unsupported archive")
    if "word/document.xml" in names:
        return _info(path, rel, size, sha, "docx")
    if "xl/workbook.xml" in names:
        return _info(path, rel, size, sha, "xlsx")
    if "ppt/presentation.xml" in names:
        return _info(path, rel, size, sha, None, problem=PROBLEM_UNSUPPORTED,
                     reason="PowerPoint (.pptx) is not supported yet")
    if ext in {".docx", ".xlsx"}:
        return _info(path, rel, size, sha, _BINARY_EXT[ext], problem=PROBLEM_CORRUPT,
                     reason="ZIP container lacks the expected OOXML parts")
    return _info(path, rel, size, sha, None, problem=PROBLEM_UNSUPPORTED, reason="unsupported archive")
