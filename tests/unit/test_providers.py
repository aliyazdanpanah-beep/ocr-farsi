"""AI providers and the Tesseract adapter, with all network/engine access mocked."""

import json
from pathlib import Path

import pytest

from conftest import raising
from helpers import make_image, make_scanned_pdf
from parsextract.ai.base import HTTPFailure
from parsextract.ai.providers import AI_REGISTRY, build_ai_providers
from parsextract.ai.providers.groq_provider import GroqProvider
from parsextract.ai.providers.nemotron_provider import NemotronProvider
from parsextract.core.exceptions import ExtractionError
from parsextract.ocr.base import tesseract_languages
from parsextract.ocr.providers import build_ocr_providers
from parsextract.ocr.providers.tesseract import TesseractProvider

KEY = "sk-test-key-0123456789abcdef"
MODEL = "m"


def groq_reply(text):
    return {"choices": [{"message": {"content": text}}]}


def nemotron_reply(text):
    return {"choices": [{"message": {"content": text}}]}


class Recorder:
    """Replaces BaseAIProvider._post_json; records requests, replays scripted replies."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []

    def __call__(self, url, headers, payload, timeout):
        self.requests.append((url, headers, payload, timeout))
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture
def image_info(project, info_for):
    return info_for(make_image(project / "data" / "p.png"))


class TestGroq:
    def test_request_shape_and_parsing(self, image_info, ctx, monkeypatch):
        rec = Recorder(groq_reply("  متن فارسی استخراج شد  "))
        provider = GroqProvider(KEY, MODEL)
        monkeypatch.setattr(provider, "_post_json", rec)
        result = provider.extract(image_info, ctx)
        url, headers, payload, timeout = rec.requests[0]
        assert url == "https://api.groq.com/openai/v1/chat/completions"
        assert headers["Authorization"] == f"Bearer {KEY}"
        assert payload["model"] == MODEL
        parts = payload["messages"][0]["content"]
        assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
        assert timeout == ctx.timeout
        assert result.pages[0].text == "متن فارسی استخراج شد"
        assert result.provider == f"groq/{MODEL}" and result.api_calls == 1
        assert result.pages[0].confidence is None  # AI gives no real confidence

    def test_not_configured_without_key(self, image_info, ctx):
        # No hardcoded default: provider must be unconfigured until key comes from env/.env
        provider = GroqProvider(None, MODEL)
        assert not provider.is_configured()
        assert provider._api_key == ""

    def test_not_configured_without_model(self, image_info, ctx):
        provider = GroqProvider(KEY)
        assert not provider.is_configured()
        assert provider.model == ""

    def test_explicit_key_is_used(self, image_info, ctx):
        provider = GroqProvider(KEY, MODEL)
        assert provider.is_configured()
        assert provider._api_key == KEY

    def test_bad_response_structure(self, image_info, ctx, monkeypatch):
        provider = GroqProvider(KEY, MODEL)
        monkeypatch.setattr(provider, "_post_json", Recorder({"unexpected": True}))
        with pytest.raises(ExtractionError) as exc:
            provider.extract(image_info, ctx)
        assert exc.value.code == "groq_bad_response"


class TestNemotron:
    def test_request_shape_and_parsing(self, image_info, ctx, monkeypatch):
        rec = Recorder(nemotron_reply("سلام دنیا"))
        provider = NemotronProvider("nvapi-FAKEKEY1234567890abcdef", MODEL)
        monkeypatch.setattr(provider, "_post_json", rec)
        result = provider.extract(image_info, ctx)
        url, headers, payload, _ = rec.requests[0]
        assert url == "https://openrouter.ai/api/v1/chat/completions"
        assert headers["Authorization"].startswith("Bearer ")
        assert payload["model"] == MODEL
        parts = payload["messages"][0]["content"]
        assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
        assert result.pages[0].text == "سلام دنیا"

    def test_bad_response_structure(self, image_info, ctx, monkeypatch):
        provider = NemotronProvider("k" * 20, MODEL)
        monkeypatch.setattr(provider, "_post_json", Recorder({"unexpected": True}))
        with pytest.raises(ExtractionError) as exc:
            provider.extract(image_info, ctx)
        assert exc.value.code == "nemotron_bad_response"


class TestHttpHandling:
    def make(self, monkeypatch, *replies, retries=2):
        monkeypatch.setattr("parsextract.ai.base.time.sleep", lambda s: None)
        provider = GroqProvider(KEY, MODEL, max_retries=retries, backoff=0.0)
        rec = Recorder(*replies)
        monkeypatch.setattr(provider, "_post_json", rec)
        return provider, rec

    def test_retries_transient_errors_then_succeeds(self, image_info, ctx, monkeypatch):
        provider, rec = self.make(monkeypatch, HTTPFailure(429), HTTPFailure(503), groq_reply("ok text here"))
        assert provider.extract(image_info, ctx).pages[0].text == "ok text here"
        assert len(rec.requests) == 3

    def test_gives_up_after_max_retries(self, image_info, ctx, monkeypatch):
        provider, rec = self.make(monkeypatch, HTTPFailure(500), retries=1)
        with pytest.raises(ExtractionError) as exc:
            provider.extract(image_info, ctx)
        assert exc.value.code == "groq_http_500" and len(rec.requests) == 2

    def test_auth_errors_are_not_retried(self, image_info, ctx, monkeypatch):
        provider, rec = self.make(monkeypatch, HTTPFailure(401, "bad key"))
        with pytest.raises(ExtractionError) as exc:
            provider.extract(image_info, ctx)
        assert exc.value.code == "groq_http_401" and len(rec.requests) == 1

    def test_secret_echoed_by_server_is_redacted(self, image_info, ctx, monkeypatch):
        provider, _ = self.make(monkeypatch, HTTPFailure(400, f"invalid key {KEY} supplied"))
        with pytest.raises(ExtractionError) as exc:
            provider.extract(image_info, ctx)
        assert KEY not in str(exc.value) and "***REDACTED***" in exc.value.message

    def test_network_timeout_is_a_clean_error(self, image_info, ctx, monkeypatch):
        provider, _ = self.make(monkeypatch, TimeoutError("slow"), retries=0)
        with pytest.raises(ExtractionError) as exc:
            provider.extract(image_info, ctx)
        assert exc.value.code == "groq_network"


class TestLimitsAndRegistry:
    def test_ai_max_pages_bounds_calls_for_a_page_filter(self, project, info_for, ctx, monkeypatch):
        # Only pages local extraction left empty are requested; the rest are already present,
        # so a partial AI pass is useful and is capped at ai.max_pages.
        info = info_for(make_scanned_pdf(project / "data" / "s.pdf", pages=5))
        ctx.page_filter = frozenset({1, 2, 3, 4, 5})
        ctx.config.ai.max_pages = 2
        provider = GroqProvider(KEY, MODEL)
        rec = Recorder(groq_reply("page text"))
        monkeypatch.setattr(provider, "_post_json", rec)
        result = provider.extract(info, ctx)
        assert len(rec.requests) == 2 and [p.page_number for p in result.pages] == [1, 2]

    def test_page_filter_is_respected(self, project, info_for, ctx, monkeypatch):
        info = info_for(make_scanned_pdf(project / "data" / "s.pdf", pages=4))
        ctx.page_filter = frozenset({3})
        provider = GroqProvider(KEY, MODEL)
        monkeypatch.setattr(provider, "_post_json", Recorder(groq_reply("three")))
        assert [p.page_number for p in provider.extract(info, ctx).pages] == [3]

    def test_registry_builds_from_config_without_hardcoded_names(self, config):
        config.api_keys = {"groq": KEY, "nemotron": "sk-test-nemotron-0123456789abcdef"}
        config.model_names = {"groq": MODEL, "nemotron": MODEL, "openai": MODEL, "gemini": MODEL}
        providers = build_ai_providers(config)
        assert set(AI_REGISTRY) == {"groq", "nemotron", "openai", "gemini"}
        assert set(providers) == {"groq", "nemotron"}
        # Providers are configured only when keys and models are supplied via config (env/.env)
        assert providers["groq"].is_configured() and providers["nemotron"].is_configured()
        assert all(p.model == MODEL for p in providers.values())

    def test_provider_order_follows_config(self, config):
        config.ai.providers = ["nemotron", "groq"]
        assert list(build_ai_providers(config)) == ["nemotron", "groq"]

    def test_unknown_names_are_ignored_by_builders(self, config):
        config.ai.providers = ["nope"]
        config.ocr.providers = ["nope"]
        assert build_ai_providers(config) == {} and build_ocr_providers(config) == {}


class TestTesseract:
    def test_language_mapping_adds_english_for_persian(self):
        assert tesseract_languages(["fa"]) == ["fas", "eng"]
        assert tesseract_languages(["en"]) == ["eng"]
        assert tesseract_languages([]) == ["eng"]

    def test_unavailable_without_binary(self, monkeypatch):
        monkeypatch.setattr("parsextract.ocr.providers.tesseract.shutil.which", lambda name: None)
        provider = TesseractProvider()
        assert not provider.is_available() and "not found" in provider.unavailable_reason()
        with pytest.raises(ExtractionError) as exc:
            provider.recognize([], ["fa"], 5)
        assert exc.value.code == "ocr_unavailable"

    def test_unavailable_when_persian_data_is_missing(self, monkeypatch):
        import pytesseract

        monkeypatch.setattr("parsextract.ocr.providers.tesseract.shutil.which", lambda n: "/usr/bin/tesseract")
        monkeypatch.setattr(pytesseract, "get_languages", lambda config="": ["eng", "ara"])
        provider = TesseractProvider(languages=["fa"])
        assert not provider.is_available() and "fas" in provider.unavailable_reason()

    def test_recognize_with_mocked_engine_and_confidence(self, monkeypatch):
        import pytesseract
        from PIL import Image

        from parsextract.core.models import PageImage

        monkeypatch.setattr("parsextract.ocr.providers.tesseract.shutil.which", lambda n: "/usr/bin/tesseract")
        monkeypatch.setattr(pytesseract, "get_languages", lambda config="": ["fas", "eng"])
        seen = {}

        def fake_string(img, lang=None, timeout=0):
            seen["lang"], seen["timeout"] = lang, timeout
            return "  متن آزمایشی  \n"

        monkeypatch.setattr(pytesseract, "image_to_string", fake_string)
        monkeypatch.setattr(
            pytesseract, "image_to_data",
            lambda img, lang=None, timeout=0, output_type=None: {"conf": ["90", "70", "-1"], "text": ["الف", "ب", ""]},
        )
        provider = TesseractProvider(compute_confidence=True, languages=["fa"])
        image = PageImage(4, Image.new("RGB", (10, 10)))
        result = provider.recognize([image], ["fa"], 7)
        assert seen == {"lang": "fas+eng", "timeout": 7}
        page = result.pages[0]
        assert page.page_number == 4 and page.text == "متن آزمایشی" and page.confidence == 0.8
        assert result.provider == "tesseract (fas+eng)"

    def test_confidence_is_null_by_default(self, monkeypatch):
        import pytesseract
        from PIL import Image

        from parsextract.core.models import PageImage

        monkeypatch.setattr("parsextract.ocr.providers.tesseract.shutil.which", lambda n: "/usr/bin/tesseract")
        monkeypatch.setattr(pytesseract, "get_languages", lambda config="": ["eng"])
        monkeypatch.setattr(pytesseract, "image_to_string", lambda *a, **k: "hello")
        provider = TesseractProvider(languages=["en"])
        result = provider.recognize([PageImage(1, Image.new("RGB", (5, 5)))], ["en"], 5)
        assert result.pages[0].confidence is None

    def test_timeout_becomes_extraction_error(self, monkeypatch):
        import pytesseract
        from PIL import Image

        from parsextract.core.models import PageImage

        monkeypatch.setattr("parsextract.ocr.providers.tesseract.shutil.which", lambda n: "/usr/bin/tesseract")
        monkeypatch.setattr(pytesseract, "get_languages", lambda config="": ["eng"])

        def boom(*a, **k):
            raise RuntimeError("Tesseract process timeout")

        monkeypatch.setattr(pytesseract, "image_to_string", boom)
        provider = TesseractProvider(languages=["en"])
        with pytest.raises(ExtractionError) as exc:
            provider.recognize([PageImage(1, Image.new("RGB", (5, 5)))], ["en"], 1)
        assert exc.value.code == "ocr_timeout"

    @pytest.mark.skipif(
        not (__import__("shutil").which("tesseract")), reason="tesseract binary not installed"
    )
    def test_real_tesseract_reads_english_image(self, project, info_for, ctx):
        """Real engine smoke test. Persian needs `fas` data, so English is used here."""
        from parsextract.extractors.image import load_page_images

        provider = TesseractProvider(languages=["en"])
        if not provider.is_available():
            pytest.skip(provider.unavailable_reason())
        info = info_for(make_image(project / "data" / "r.png", "HELLO WORLD 2024"))
        result = provider.recognize(load_page_images(info, ctx), ["en"], 30)
        assert "HELLO" in result.pages[0].text.upper()
