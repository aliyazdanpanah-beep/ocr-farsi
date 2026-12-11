"""Local OCR through Bina 0.4 Microscopy (Persian page OCR, ONNX Runtime on CPU).

The model is third-party and licensed CC BY-NC 4.0 (NON-COMMERCIAL use only), so it is never
bundled and never on by default: it runs only when selected (`parsextract process --bina` or
`ocr.providers = ["bina", ...]`). When it is unavailable, fails, or its output is rejected by the
validator, the pipeline falls through to the next OCR provider (Tesseract by default).
"""

from __future__ import annotations

import importlib.util
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path
from typing import Any, Iterable, Optional

from parsextract.core.exceptions import ExtractionError
from parsextract.core.models import ExtractionResult, PageContent, PageImage
from parsextract.ocr.bina_model import describe_status

_MODULE_NAME = "parsextract_bina_microscopy"


def _load_engine(model_dir: Path, reader: str, single: bool, threads: int) -> Any:
    """Import `microscopy.py` from the model folder and build the ONNX CPU engine.

    The backend is forced to ONNX on the CPU: PyTorch is never needed or used.
    """
    script = model_dir / "microscopy.py"
    spec = importlib.util.spec_from_file_location(_MODULE_NAME, script)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {script}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Microscopy(device="cpu", single=single, threads=threads, backend="onnx", reader=reader)


class BinaProvider:
    name = "bina"

    def __init__(
        self,
        model_dir: Path,
        reader: str = "reader.onnx",
        single: bool = False,
        threads: int = 4,
        compute_confidence: bool = False,
    ) -> None:
        self.model_dir = Path(model_dir)
        self.reader = reader
        self.single = single
        self.threads = threads
        self.compute_confidence = compute_confidence
        self._reason: Optional[str] = None
        self._checked = False
        self._engine: Any = None

    # -- availability -----------------------------------------------------------------
    def _check(self) -> None:
        if self._checked:
            return
        self._checked = True
        _ready, self._reason = describe_status(self.model_dir, self.reader)

    def is_available(self) -> bool:
        self._check()
        return self._reason is None

    def unavailable_reason(self) -> Optional[str]:
        self._check()
        return self._reason

    # -- recognition ------------------------------------------------------------------
    def _get_engine(self) -> Any:
        if self._engine is None:
            try:
                self._engine = _load_engine(self.model_dir, self.reader, self.single, self.threads)
            except Exception as exc:  # noqa: BLE001 - a broken model must fall back, not crash the run
                raise ExtractionError("ocr_failed", f"bina could not be loaded: {type(exc).__name__}: {exc}") from exc
        return self._engine

    def recognize(self, images: Iterable[PageImage], languages: list[str], timeout: float) -> ExtractionResult:
        if not self.is_available():
            raise ExtractionError("ocr_unavailable", self._reason or "bina unavailable")
        engine = self._get_engine()

        started = time.monotonic()
        pages: list[PageContent] = []
        # One worker thread: lets us enforce a per-page timeout (ONNX Runtime has none of its own).
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="bina")
        try:
            for item in images:
                future = pool.submit(engine, item.image)
                try:
                    result = future.result(timeout=timeout)
                except FutureTimeout as exc:
                    future.cancel()
                    raise ExtractionError("ocr_timeout", f"bina timed out on page {item.page_number}") from exc
                except Exception as exc:  # noqa: BLE001
                    raise ExtractionError("ocr_failed", f"bina failed: {type(exc).__name__}") from exc
                pages.append(
                    PageContent(item.page_number, str(result.get("text", "")).strip(), self._confidence(result), "ocr")
                )
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        return ExtractionResult(
            pages=pages,
            method="ocr",
            provider=f"bina-0.4-microscopy ({self.reader})",
            duration_ms=int((time.monotonic() - started) * 1000),
        )

    def _confidence(self, result: dict) -> Optional[float]:
        """Length-weighted mean of the line scores. A model score, not a calibrated probability."""
        if not self.compute_confidence:
            return None
        lines = result.get("lines") or []
        weights = [max(1, len(str(line.get("text", "")).replace(" ", ""))) for line in lines]
        if not lines:
            return None
        total = sum(weights)
        return round(sum(float(line.get("confidence", 0.0)) * w for line, w in zip(lines, weights)) / total, 4)
