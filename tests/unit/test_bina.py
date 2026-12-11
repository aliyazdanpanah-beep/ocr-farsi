"""Bina OCR engine: model files, availability, recognition, timeout and the fallback to Tesseract.

No model, network or onnxruntime is needed: the real engine is replaced by fakes and the model
folder by empty files, so these tests run in CI exactly like the rest of the suite.
"""

import sys
import threading
import types
from pathlib import Path

import pytest

from conftest import FakeOCR
from helpers import FA_LONG, make_image, make_scanned_pdf
from parsextract.core.config import load_config
from parsextract.core.exceptions import ConfigError, ExtractionError
from parsextract.core.models import AttemptStatus, DocState, PageImage
from parsextract.extractors import default_extractors
from parsextract.ocr import bina_model
from parsextract.ocr.providers import OCR_REGISTRY, bina_first, build_ocr_providers
from parsextract.ocr.providers import bina as bina_module
from parsextract.ocr.providers.bina import BinaProvider
from parsextract.pipeline.orchestrator import Orchestrator
from parsextract.pipeline.strategy import Registry
from parsextract.reporting.logger import RecordingReporter
from parsextract.validation.quality import QualityValidator


# -- helpers ---------------------------------------------------------------------------
def make_model_dir(path: Path, reader: str = "reader.onnx") -> Path:
    path.mkdir(parents=True, exist_ok=True)
    for name in bina_model.CODE_FILES + bina_model.DETECTOR_FILES + (reader,):
        (path / name).write_bytes(b"x")
    return path


@pytest.fixture
def deps_ok(monkeypatch):
    monkeypatch.setattr(bina_model, "missing_python_packages", lambda: [])


class FakeEngine:
    """Stands in for `microscopy.Microscopy`: returns the scripted result for each call."""

    def __init__(self, results=None, error=None, block=None):
        self.results = list(results or [{"text": "  متن بینا  ", "lines": []}])
        self.error = error
        self.block = block
        self.calls = 0

    def __call__(self, image):
        self.calls += 1
        if self.block is not None:
            self.block.wait(5)
        if self.error:
            raise self.error
        return self.results[min(self.calls - 1, len(self.results) - 1)]


def provider_with(monkeypatch, tmp_path, engine, **kwargs) -> BinaProvider:
    make_model_dir(tmp_path / "bina", kwargs.get("reader", "reader.onnx"))
    monkeypatch.setattr(bina_module, "_load_engine", lambda *a, **k: engine)
    return BinaProvider(tmp_path / "bina", **kwargs)


def page(number=1):
    from PIL import Image

    return PageImage(number, Image.new("RGB", (8, 8), "white"))


# -- model files -------------------------------------------------------------------------
class TestModelFiles:
    def test_pinned_revision_is_a_full_commit_hash(self):
        assert len(bina_model.BINA_REVISION) == 40 and set(bina_model.BINA_REVISION) <= set("0123456789abcdef")

    def test_license_notice_says_non_commercial(self):
        assert "NON-COMMERCIAL" in bina_model.BINA_NOTICE and "CC BY-NC 4.0" in bina_model.BINA_NOTICE

    def test_only_onnx_cpu_files_are_downloaded(self):
        assert "reader.safetensors" not in bina_model.DOWNLOAD_FILES
        assert {"microscopy.py", "bina_rtl.py", "vocab.json", "det_main.onnx", "det_print.onnx", "reader.onnx"} <= set(
            bina_model.DOWNLOAD_FILES
        )

    def test_missing_files_lists_what_is_absent(self, tmp_path):
        assert set(bina_model.missing_files(tmp_path)) == set(
            bina_model.CODE_FILES + bina_model.DETECTOR_FILES + ("reader.onnx",)
        )
        make_model_dir(tmp_path / "m")
        assert bina_model.missing_files(tmp_path / "m") == []

    def test_the_int8_reader_is_checked_when_selected(self, tmp_path):
        make_model_dir(tmp_path / "m")  # has reader.onnx only
        assert bina_model.missing_files(tmp_path / "m", "reader.int8.onnx") == ["reader.int8.onnx"]

    def test_status_names_the_download_command(self, tmp_path):
        ready, reason = bina_model.describe_status(tmp_path / "nothing")
        assert not ready and "parsextract bina download" in reason

    def test_status_names_missing_python_packages(self, tmp_path, monkeypatch):
        make_model_dir(tmp_path / "m")
        monkeypatch.setattr(bina_model, "missing_python_packages", lambda: ["onnxruntime", "rapidfuzz"])
        ready, reason = bina_model.describe_status(tmp_path / "m")
        assert not ready and "onnxruntime" in reason and "parsextract[bina]" in reason

    def test_status_ready(self, tmp_path, deps_ok):
        make_model_dir(tmp_path / "m")
        assert bina_model.describe_status(tmp_path / "m") == (True, None)

    def test_download_passes_the_pin_and_the_file_filter(self, tmp_path, monkeypatch):
        seen = {}

        def fake_snapshot(**kwargs):
            seen.update(kwargs)
            make_model_dir(Path(kwargs["local_dir"]), "reader.int8.onnx")
            make_model_dir(Path(kwargs["local_dir"]))

        monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(snapshot_download=fake_snapshot))
        target = tmp_path / "models" / "bina"
        assert bina_model.download_model(target) == target
        assert seen["repo_id"] == bina_model.BINA_REPO_ID and seen["revision"] == bina_model.BINA_REVISION
        assert "reader.safetensors" not in seen["allow_patterns"]

    def test_download_failure_is_a_config_error(self, tmp_path, monkeypatch):
        def boom(**kwargs):
            raise OSError("offline")

        monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(snapshot_download=boom))
        with pytest.raises(ConfigError) as exc:
            bina_model.download_model(tmp_path / "m")
        assert "could not download" in str(exc.value) and "OSError" in str(exc.value)

    def test_incomplete_download_is_reported(self, tmp_path, monkeypatch):
        monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(snapshot_download=lambda **k: None))
        with pytest.raises(ConfigError) as exc:
            bina_model.download_model(tmp_path / "m")
        assert "missing" in str(exc.value)

    def test_download_without_huggingface_hub(self, tmp_path, monkeypatch):
        monkeypatch.setitem(sys.modules, "huggingface_hub", None)  # makes the import fail
        with pytest.raises(ConfigError) as exc:
            bina_model.download_model(tmp_path / "m")
        assert "parsextract[bina]" in str(exc.value)


# -- availability ------------------------------------------------------------------------
class TestAvailability:
    def test_unavailable_without_model_files(self, tmp_path):
        provider = BinaProvider(tmp_path / "none")
        assert not provider.is_available() and "bina download" in provider.unavailable_reason()

    def test_unavailable_without_python_packages(self, tmp_path, monkeypatch):
        make_model_dir(tmp_path / "m")
        monkeypatch.setattr(bina_model, "missing_python_packages", lambda: ["onnxruntime"])
        provider = BinaProvider(tmp_path / "m")
        assert not provider.is_available() and "onnxruntime" in provider.unavailable_reason()

    def test_available_when_everything_is_present(self, tmp_path, deps_ok):
        make_model_dir(tmp_path / "m")
        provider = BinaProvider(tmp_path / "m")
        assert provider.is_available() and provider.unavailable_reason() is None

    def test_recognize_when_unavailable_raises_a_clean_error(self, tmp_path):
        with pytest.raises(ExtractionError) as exc:
            BinaProvider(tmp_path / "none").recognize([], ["fa"], 5)
        assert exc.value.code == "ocr_unavailable"


# -- recognition -------------------------------------------------------------------------
class TestRecognize:
    def test_text_is_stripped_and_pages_keep_their_numbers(self, tmp_path, monkeypatch, deps_ok):
        engine = FakeEngine([{"text": "  صفحه سه \n", "lines": []}, {"text": "صفحه پنج", "lines": []}])
        provider = provider_with(monkeypatch, tmp_path, engine)
        result = provider.recognize([page(3), page(5)], ["fa"], 5)
        assert [(p.page_number, p.text, p.method) for p in result.pages] == [(3, "صفحه سه", "ocr"), (5, "صفحه پنج", "ocr")]
        assert result.method == "ocr" and result.provider == "bina-0.4-microscopy (reader.onnx)"

    def test_confidence_is_null_by_default(self, tmp_path, monkeypatch, deps_ok):
        engine = FakeEngine([{"text": "x", "lines": [{"text": "x", "confidence": 0.9}]}])
        provider = provider_with(monkeypatch, tmp_path, engine)
        assert provider.recognize([page()], ["fa"], 5).pages[0].confidence is None

    def test_confidence_is_length_weighted_when_requested(self, tmp_path, monkeypatch, deps_ok):
        lines = [{"text": "abcd", "confidence": 0.9}, {"text": "ab", "confidence": 0.6}]
        engine = FakeEngine([{"text": "abcd\nab", "lines": lines}])
        provider = provider_with(monkeypatch, tmp_path, engine, compute_confidence=True)
        assert provider.recognize([page()], ["fa"], 5).pages[0].confidence == 0.8  # (4*.9 + 2*.6) / 6

    def test_confidence_is_null_for_a_page_without_lines(self, tmp_path, monkeypatch, deps_ok):
        provider = provider_with(monkeypatch, tmp_path, FakeEngine([{"text": "", "lines": []}]), compute_confidence=True)
        assert provider.recognize([page()], ["fa"], 5).pages[0].confidence is None

    def test_int8_reader_shows_in_the_provider_name(self, tmp_path, monkeypatch, deps_ok):
        provider = provider_with(monkeypatch, tmp_path, FakeEngine(), reader="reader.int8.onnx")
        assert provider.recognize([page()], ["fa"], 5).provider.endswith("(reader.int8.onnx)")

    def test_engine_failure_becomes_ocr_failed_without_leaking_details(self, tmp_path, monkeypatch, deps_ok):
        provider = provider_with(monkeypatch, tmp_path, FakeEngine(error=ValueError("secret path /home/x")))
        with pytest.raises(ExtractionError) as exc:
            provider.recognize([page()], ["fa"], 5)
        assert exc.value.code == "ocr_failed" and "ValueError" in exc.value.message and "secret" not in exc.value.message

    def test_timeout_becomes_ocr_timeout(self, tmp_path, monkeypatch, deps_ok):
        release = threading.Event()
        provider = provider_with(monkeypatch, tmp_path, FakeEngine(block=release))
        try:
            with pytest.raises(ExtractionError) as exc:
                provider.recognize([page(2)], ["fa"], 0.05)
        finally:
            release.set()
        assert exc.value.code == "ocr_timeout" and "page 2" in exc.value.message

    def test_a_model_that_cannot_be_loaded_is_ocr_failed(self, tmp_path, monkeypatch, deps_ok):
        make_model_dir(tmp_path / "bina")

        def broken(*args, **kwargs):
            raise RuntimeError("bad onnx file")

        monkeypatch.setattr(bina_module, "_load_engine", broken)
        with pytest.raises(ExtractionError) as exc:
            BinaProvider(tmp_path / "bina").recognize([page()], ["fa"], 5)
        assert exc.value.code == "ocr_failed" and "could not be loaded" in exc.value.message

    def test_the_engine_is_loaded_once(self, tmp_path, monkeypatch, deps_ok):
        make_model_dir(tmp_path / "bina")
        loads = []
        monkeypatch.setattr(bina_module, "_load_engine", lambda *a, **k: loads.append(1) or FakeEngine())
        provider = BinaProvider(tmp_path / "bina")
        provider.recognize([page()], ["fa"], 5)
        provider.recognize([page()], ["fa"], 5)
        assert loads == [1]

    def test_load_engine_builds_the_onnx_cpu_pipeline_from_the_model_folder(self, tmp_path):
        """The real loader, against a stand-in `microscopy.py` that records its constructor call."""
        folder = tmp_path / "bina"
        folder.mkdir()
        (folder / "microscopy.py").write_text(
            "class Microscopy:\n"
            "    def __init__(self, **kwargs):\n"
            "        self.kwargs = kwargs\n",
            encoding="utf-8",
        )
        engine = bina_module._load_engine(folder, "reader.int8.onnx", True, 2)
        assert engine.kwargs == {"device": "cpu", "single": True, "threads": 2, "backend": "onnx", "reader": "reader.int8.onnx"}


# -- registry and configuration ------------------------------------------------------------
class TestRegistryAndConfig:
    def test_bina_is_registered(self):
        assert "bina" in OCR_REGISTRY and "tesseract" in OCR_REGISTRY

    def test_default_ocr_is_still_tesseract_only(self, config):
        assert config.ocr.providers == ["tesseract"]
        assert list(build_ocr_providers(config)) == ["tesseract"]

    def test_provider_is_built_from_the_config(self, config):
        config.ocr.providers = ["bina"]
        config.ocr.bina_reader = "reader.int8.onnx"
        config.ocr.bina_single = True
        config.ocr.bina_threads = 2
        provider = build_ocr_providers(config)["bina"]
        assert isinstance(provider, BinaProvider)
        assert (provider.model_dir, provider.reader, provider.single, provider.threads) == (
            config.data_path.parent / "models" / "bina", "reader.int8.onnx", True, 2,
        )

    @pytest.mark.parametrize(
        ("given", "expected"),
        [
            ([], ["bina", "tesseract"]),
            (["tesseract"], ["bina", "tesseract"]),
            (["bina", "tesseract"], ["bina", "tesseract"]),
            (["bina"], ["bina", "tesseract"]),
            (["other", "tesseract"], ["bina", "other", "tesseract"]),
        ],
    )
    def test_bina_first_keeps_tesseract_as_the_fallback(self, given, expected):
        assert bina_first(given) == expected

    def test_bina_first_does_not_modify_its_argument(self):
        original = ["tesseract"]
        bina_first(original)
        assert original == ["tesseract"]

    def test_defaults_and_validation(self, project):
        cfg = load_config(project, environ={})
        assert (cfg.ocr.bina_model_dir, cfg.ocr.bina_reader, cfg.ocr.bina_single, cfg.ocr.bina_threads) == (
            "models/bina", "reader.onnx", False, 4,
        )
        with pytest.raises(ConfigError, match="bina_reader"):
            load_config(project, overrides={"ocr": {"bina_reader": "reader.safetensors"}}, environ={})
        with pytest.raises(ConfigError, match="bina_threads"):
            load_config(project, overrides={"ocr": {"bina_threads": 0}}, environ={})
        with pytest.raises(ConfigError, match="bina_model_dir"):
            load_config(project, overrides={"ocr": {"bina_model_dir": " "}}, environ={})

    def test_toml_and_environment_settings(self, project):
        (project / "config").mkdir()
        (project / "config" / "parsextract.toml").write_text(
            '[ocr]\nproviders = ["bina", "tesseract"]\nbina_single = true\nbina_reader = "reader.int8.onnx"\n'
        )
        cfg = load_config(project, environ={"PARSEXTRACT_BINA_DIR": "weights"})
        assert cfg.ocr.providers == ["bina", "tesseract"] and cfg.ocr.bina_single and cfg.ocr.bina_reader == "reader.int8.onnx"
        assert cfg.bina_model_path == project / "weights"


# -- fallback in the pipeline ----------------------------------------------------------------
def pipeline(config, bina, tesseract):
    config.ocr.providers = ["bina", "tesseract"]
    registry = Registry(extractors=default_extractors(), ocr_providers={"bina": bina, "tesseract": tesseract})
    return Orchestrator(config, registry, QualityValidator(config.validation), RecordingReporter())


def ocr_attempts(result):
    return [(a.provider, a.status) for a in result.attempts if a.method == "ocr"]


class TestFallbackToTesseract:
    def test_bina_success_means_tesseract_is_never_called(self, project, config, info_for, tmp_path, monkeypatch, deps_ok):
        bina = provider_with(monkeypatch, tmp_path, FakeEngine([{"text": FA_LONG, "lines": []}]))
        tesseract = FakeOCR(FA_LONG)
        result = pipeline(config, bina, tesseract).process_document(info_for(make_scanned_pdf(project / "data" / "s.pdf")))
        assert result.status == DocState.COMPLETED and result.provider.startswith("bina-0.4-microscopy")
        assert tesseract.calls == []
        assert ocr_attempts(result) == [("bina", AttemptStatus.SUCCESS)]

    def test_unavailable_bina_is_skipped_and_tesseract_reads_the_file(self, project, config, info_for, tmp_path):
        bina = BinaProvider(tmp_path / "no-model")
        tesseract = FakeOCR(FA_LONG)
        result = pipeline(config, bina, tesseract).process_document(info_for(make_scanned_pdf(project / "data" / "s.pdf")))
        assert result.status == DocState.COMPLETED and result.provider == "fake-ocr"
        assert ocr_attempts(result) == [("bina", AttemptStatus.SKIPPED), ("tesseract", AttemptStatus.SUCCESS)]
        assert "bina download" in next(a for a in result.attempts if a.provider == "bina").reason

    def test_bina_crash_falls_back_to_tesseract(self, project, config, info_for, tmp_path, monkeypatch, deps_ok):
        bina = provider_with(monkeypatch, tmp_path, FakeEngine(error=RuntimeError("onnx exploded")))
        tesseract = FakeOCR(FA_LONG)
        result = pipeline(config, bina, tesseract).process_document(info_for(make_scanned_pdf(project / "data" / "s.pdf")))
        assert result.status == DocState.COMPLETED and result.provider == "fake-ocr"
        assert ocr_attempts(result) == [("bina", AttemptStatus.ERROR), ("tesseract", AttemptStatus.SUCCESS)]
        assert "ocr_failed" in next(a for a in result.attempts if a.provider == "bina").reason

    def test_bina_timeout_falls_back_to_tesseract(self, project, config, info_for, tmp_path, monkeypatch, deps_ok):
        release = threading.Event()
        bina = provider_with(monkeypatch, tmp_path, FakeEngine(block=release))
        config.extraction.timeout_seconds = 0.05
        tesseract = FakeOCR(FA_LONG)
        try:
            result = pipeline(config, bina, tesseract).process_document(info_for(make_scanned_pdf(project / "data" / "s.pdf")))
        finally:
            release.set()
        assert result.status == DocState.COMPLETED and result.provider == "fake-ocr"
        assert "ocr_timeout" in next(a for a in result.attempts if a.provider == "bina").reason

    def test_output_rejected_by_validation_falls_back_to_tesseract(self, project, config, info_for, tmp_path, monkeypatch, deps_ok):
        bina = provider_with(monkeypatch, tmp_path, FakeEngine([{"text": "", "lines": []}]))  # reads nothing
        tesseract = FakeOCR(FA_LONG)
        result = pipeline(config, bina, tesseract).process_document(info_for(make_scanned_pdf(project / "data" / "s.pdf")))
        assert result.status == DocState.COMPLETED and result.provider == "fake-ocr"
        assert ocr_attempts(result) == [("bina", AttemptStatus.REJECTED), ("tesseract", AttemptStatus.SUCCESS)]

    def test_images_use_bina_first_too(self, project, config, info_for, tmp_path, monkeypatch, deps_ok):
        bina = provider_with(monkeypatch, tmp_path, FakeEngine([{"text": FA_LONG, "lines": []}]))
        result = pipeline(config, bina, FakeOCR(FA_LONG)).process_document(info_for(make_image(project / "data" / "i.png")))
        assert result.status == DocState.COMPLETED and ocr_attempts(result) == [("bina", AttemptStatus.SUCCESS)]

    def test_both_engines_unavailable_is_a_clean_failure(self, project, config, info_for, tmp_path):
        result = pipeline(config, BinaProvider(tmp_path / "none"), FakeOCR("", available=False)).process_document(
            info_for(make_image(project / "data" / "i.png"))
        )
        assert result.status == DocState.FAILED and result.errors[0]["code"] == "no_available_method"
        assert [a.status for a in result.attempts if a.method == "ocr"] == [AttemptStatus.SKIPPED] * 2

    def test_both_engines_failing_on_a_scan_is_a_clean_failure(self, project, config, info_for, tmp_path):
        result = pipeline(config, BinaProvider(tmp_path / "none"), FakeOCR("", available=False)).process_document(
            info_for(make_scanned_pdf(project / "data" / "s.pdf"))
        )
        assert result.status == DocState.FAILED and result.errors[0]["code"] == "all_methods_failed"
