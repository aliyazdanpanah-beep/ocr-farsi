"""The "more information" notice shown under CLI output and on every -h/--help page."""

from __future__ import annotations

import os
import sys
from typing import Optional, TextIO

DOCS_URL = "https://ocr-farsi-docs.vercel.app/"
DOCS_NOTICE = f"For more information, visit the documentation: {DOCS_URL}"

_BLUE = "\033[94m"
_RESET = "\033[0m"


def _enable_windows_vt() -> bool:
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(kernel32.SetConsoleMode(handle, mode.value | 0x0004))
    except Exception:
        return False


def supports_color(stream: TextIO) -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    isatty = getattr(stream, "isatty", None)
    if not (callable(isatty) and isatty()):
        return False
    if os.environ.get("TERM") == "dumb":
        return False
    if sys.platform == "win32":
        return _enable_windows_vt()
    return True


def notice(stream: TextIO) -> str:
    """The notice, in blue when the stream is a colour-capable terminal, plain text otherwise."""
    return f"{_BLUE}{DOCS_NOTICE}{_RESET}" if supports_color(stream) else DOCS_NOTICE


def print_notice(stream: Optional[TextIO] = None) -> None:
    stream = stream or sys.stderr
    stream.write("\n" + notice(stream) + "\n")
    stream.flush()
