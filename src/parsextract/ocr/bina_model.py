"""Locating, checking and downloading the Bina 0.4 Microscopy model files.

Bina is a third-party model (https://huggingface.co/Reza2kn/Bina-0.4-Microscopy) published under
CC BY-NC 4.0: it may NOT be used commercially. Nothing from it is bundled with ParsExtract. The
files are fetched only when the user runs `parsextract bina download --accept-license`, and they
are pinned to one commit so the code that gets executed cannot change underneath the user.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from parsextract.core.exceptions import ConfigError

BINA_REPO_ID = "Reza2kn/Bina-0.4-Microscopy"
# Pinned on purpose: `microscopy.py` is executed, so a later upstream change must not be picked up silently.
BINA_REVISION = "af1c77607bf5fc779628e66cb7ace4dc3889fdd1"
BINA_URL = "https://huggingface.co/Reza2kn/Bina-0.4-Microscopy"
BINA_LICENSE = "CC BY-NC 4.0"
BINA_NOTICE = (
    f"Bina 0.4 Microscopy is licensed {BINA_LICENSE}: NON-COMMERCIAL use only. "
    f"Do not use it in a commercial product or service. Model page: {BINA_URL}"
)

READERS = ("reader.onnx", "reader.int8.onnx")
# Only what the ONNX CPU backend needs (the PyTorch weights, charts and examples are skipped).
CODE_FILES = ("microscopy.py", "bina_rtl.py", "vocab.json")
DETECTOR_FILES = ("det_main.onnx", "det_print.onnx")
DOWNLOAD_FILES = CODE_FILES + DETECTOR_FILES + READERS

# import name -> pip name, for the optional `bina` extra
PYTHON_DEPENDENCIES = {
    "numpy": "numpy",
    "cv2": "opencv-python-headless",
    "onnxruntime": "onnxruntime",
    "rapidfuzz": "rapidfuzz",
    "PIL": "pillow",
}


def missing_files(model_dir: Path, reader: str = "reader.onnx") -> list[str]:
    """Names of required model files that are not present in `model_dir`."""
    needed = CODE_FILES + DETECTOR_FILES + (reader,)
    return [name for name in needed if not (model_dir / name).is_file()]


def missing_python_packages() -> list[str]:
    """pip names of the optional dependencies that cannot be imported."""
    import importlib.util

    return [pip for module, pip in PYTHON_DEPENDENCIES.items() if importlib.util.find_spec(module) is None]


def download_model(model_dir: Path, revision: str = BINA_REVISION) -> Path:
    """Download the pinned Bina files into `model_dir`. Needs `huggingface_hub` and network access."""
    try:
        from huggingface_hub import snapshot_download
    except ImportError as exc:
        raise ConfigError("huggingface_hub is required to download the model: pip install 'parsextract[bina]'") from exc
    model_dir.mkdir(parents=True, exist_ok=True)
    try:
        snapshot_download(
            repo_id=BINA_REPO_ID,
            revision=revision,
            local_dir=str(model_dir),
            allow_patterns=list(DOWNLOAD_FILES),
        )
    except Exception as exc:  # noqa: BLE001 - network / hub errors come in many shapes
        raise ConfigError(f"could not download the Bina model: {type(exc).__name__}: {exc}") from exc
    absent = missing_files(model_dir, READERS[-1]) or missing_files(model_dir)
    if absent:
        raise ConfigError("the download finished but these files are missing: " + ", ".join(absent))
    return model_dir


def describe_status(model_dir: Path, reader: str = "reader.onnx") -> tuple[bool, Optional[str]]:
    """(ready, reason). `reason` explains the first problem found, or is None when ready."""
    absent = missing_files(model_dir, reader)
    if absent:
        return False, f"Bina model files not found in {model_dir} (missing: {', '.join(absent)}); run `parsextract bina download --accept-license`"
    packages = missing_python_packages()
    if packages:
        return False, "missing Python packages: " + ", ".join(packages) + " (pip install 'parsextract[bina]')"
    return True, None
