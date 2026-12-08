"""AI endpoints (API styles) and the Tesseract adapter, with all network/engine access mocked."""

import copy
import json
from pathlib import Path

import pytest

from conftest import raising
from helpers import make_image, make_scanned_pdf
from parsextract.ai.base import HTTPFailure
from parsextract.ai.providers import STYLE_REGISTRY, build_ai_providers
from parsextract.ai.providers.gemini_provider import GeminiProvider
from parsextract.ai.providers.openai_compat import OpenAICompatProvider
from parsextract.core.ai_endpoints import AI_STYLES, AIEndpoint
from parsextract.core.exceptions import ExtractionError
from parsextract.ocr.base import tesseract_languages
from parsextract.ocr.providers import build_ocr_providers
from parsextract.ocr.providers.tesseract import TesseractProvider

KEY = "sk-test-key-0123456789abcdef"
MODEL = "m"
URL = "https://api.example.com/v1"


def endpoint(slot=1, url=URL, key=KEY, model=MODEL, style="openai", name=None):
    return AIEndpoint(slot=slot, name=name or f"ai{slot}", base_url=url, api_key=key, model=model, style=style)


def openai_provider(**kwargs):
    retries = kwargs.pop("max_retries", 2)
    backoff = kwargs.pop("backoff", 1.0)
    return OpenAICompatProvider(endpoint(**kwargs), max_retries=retries, backoff=backoff)


def openai_reply(text):
    return {"choices": [{"message": {"content": text}}]}


class Recorder:
    """Replaces BaseAIProvider._post_json; records requests, replays scripted replies."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []

    def __call__(self, url, headers, payload, timeout):
        self.requests.append((url, headers, copy.deepcopy(payload), timeout))  # the provider may edit it later
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture
def image_info(project, info_for):
    return info_for(make_image(project / "data" / "p.png"))


class TestOpenAIStyle:
    def test_request_shape_and_parsing(self, image_info, ctx, monkeypatch):
        rec = Recorder(openai_reply("  متن فارسی استخراج شد  "))
        provider = openai_provider()
        monkeypatch.setattr(provider, "_post_json", rec)
        result = provider.extract(image_info, ctx)
        url, headers, payload, timeout = rec.requests[0]
        assert url == "https://api.example.com/v1/chat/completions"
        assert headers["Authorization"] == f"Bearer {KEY}"
        assert payload["model"] == MODEL
        assert payload["temperature"] == 0.0 and payload["max_tokens"] == 4096
        parts = payload["messages"][0]["content"]
        assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
        assert timeout == ctx.timeout
        assert result.pages[0].text == "متن فارسی استخراج شد"
        assert result.provider == f"api.example.com/{MODEL}" and result.api_calls == 1
        assert result.pages[0].confidence is None  # AI gives no real confidence

    @pytest.mark.parametrize(
        ("base", "expected"),
        [
            ("https://api.groq.com/openai/v1", "https://api.groq.com/openai/v1/chat/completions"),
            ("https://api.groq.com/openai/v1/", "https://api.groq.com/openai/v1/chat/completions"),
            ("https://openrouter.ai/api/v1/chat/completions", "https://openrouter.ai/api/v1/chat/completions"),
            ("https://x.example.com/v1/chat/completions/", "https://x.example.com/v1/chat/completions"),
            ("http://localhost:11434/v1", "http://localhost:11434/v1/chat/completions"),
        ],
    )
    def test_base_url_with_or_without_the_final_path(self, base, expected):
        assert openai_provider(url=base).url == expected

    def test_model_name_is_sent_verbatim(self, image_info, ctx, monkeypatch):
        provider = openai_provider(model="meta-llama/llama-4-scout:free")
        rec = Recorder(openai_reply("x"))
        monkeypatch.setattr(provider, "_post_json", rec)
        provider.extract(image_info, ctx)
        assert rec.requests[0][2]["model"] == "meta-llama/llama-4-scout:free"

    def test_local_server_without_key_sends_no_authorization(self, image_info, ctx, monkeypatch):
        provider = openai_provider(url="http://localhost:11434/v1", key="")
        assert provider.is_configured()
        rec = Recorder(openai_reply("x"))
        monkeypatch.setattr(provider, "_post_json", rec)
        provider.extract(image_info, ctx)
        assert "Authorization" not in rec.requests[0][1]

    def test_remote_endpoint_without_key_or_model_is_not_configured(self):
        assert not openai_provider(key="").is_configured()
        assert not openai_provider(model="").is_configured()
        assert openai_provider().is_configured()

    def test_bad_response_structure(self, image_info, ctx, monkeypatch):
        provider = openai_provider(name="mine")
        monkeypatch.setattr(provider, "_post_json", Recorder({"unexpected": True}))
        with pytest.raises(ExtractionError) as exc:
            provider.extract(image_info, ctx)
        assert exc.value.code == "mine_bad_response"


class TestGeminiStyle:
    @pytest.mark.parametrize(
        "base",
        [
            "https://generativelanguage.googleapis.com/v1beta",
            "https://generativelanguage.googleapis.com/v1beta/",
            "https://generativelanguage.googleapis.com/v1beta/models",
            "https://generativelanguage.googleapis.com/v1beta/models/gem-1:generateContent",
        ],
    )
    def test_url_is_built_from_any_of_the_accepted_bases(self, base):
        provider = GeminiProvider(endpoint(url=base, model="models/gem-1", style="gemini"))
        assert provider.url == "https://generativelanguage.googleapis.com/v1beta/models/gem-1:generateContent"

    def test_request_shape_and_parsing(self, image_info, ctx, monkeypatch):
        provider = GeminiProvider(endpoint(url="https://generativelanguage.googleapis.com/v1beta", style="gemini"))
        rec = Recorder({"candidates": [{"content": {"parts": [{"text": "سلام "}, {"text": "دنیا"}]}}]})
        monkeypatch.setattr(provider, "_post_json", rec)
        result = provider.extract(image_info, ctx)
        url, headers, payload, _ = rec.requests[0]
        assert url.endswith("/models/m:generateContent") and "key=" not in url
        assert headers == {"x-goog-api-key": KEY}
        assert payload["generationConfig"] == {"temperature": 0.0, "maxOutputTokens": 4096}
        assert payload["contents"][0]["parts"][1]["inline_data"]["mime_type"] == "image/png"
        assert result.pages[0].text == "سلام دنیا"

    def test_blocked_prompt_is_a_clean_error(self, image_info, ctx, monkeypatch):
        provider = GeminiProvider(endpoint(style="gemini", name="g"))
        monkeypatch.setattr(provider, "_post_json", Recorder({"promptFeedback": {"blockReason": "SAFETY"}}))
        with pytest.raises(ExtractionError) as exc:
            provider.extract(image_info, ctx)
        assert exc.value.code == "g_empty_response" and "SAFETY" in exc.value.message


class TestOpenAITolerance:
    """Servers differ in small ways; the provider adapts instead of assuming one vendor."""

    def make(self, monkeypatch, *replies, **kwargs):
        monkeypatch.setattr("parsextract.ai.base.time.sleep", lambda s: None)
        provider = openai_provider(max_retries=0, backoff=0.0, **kwargs)
        rec = Recorder(*replies)
        monkeypatch.setattr(provider, "_post_json", rec)
        return provider, rec

    def test_content_as_a_list_of_parts(self, image_info, ctx, monkeypatch):
        reply = {"choices": [{"message": {"content": [{"type": "text", "text": "الف "}, {"type": "text", "text": "ب"}]}}]}
        provider, _ = self.make(monkeypatch, reply)
        assert provider.extract(image_info, ctx).pages[0].text == "الف ب"

    def test_null_content_is_an_empty_page_not_a_crash(self, image_info, ctx, monkeypatch):
        provider, _ = self.make(monkeypatch, {"choices": [{"message": {"content": None, "reasoning_content": "thinking"}}]})
        assert provider.extract(image_info, ctx).pages[0].text == ""

    def test_error_object_with_http_200(self, image_info, ctx, monkeypatch):
        provider, _ = self.make(monkeypatch, {"error": {"message": f"quota exceeded for {KEY}"}}, name="x")
        with pytest.raises(ExtractionError) as exc:
            provider.extract(image_info, ctx)
        assert exc.value.code == "x_api_error" and "quota exceeded" in exc.value.message and KEY not in exc.value.message

    def test_unknown_structure_lists_keys_not_values(self, image_info, ctx, monkeypatch):
        provider, _ = self.make(monkeypatch, {"result": "secret-looking-value", "other": 1})
        with pytest.raises(ExtractionError) as exc:
            provider.extract(image_info, ctx)
        assert "other" in exc.value.message and "secret-looking-value" not in exc.value.message

    def test_reply_cut_at_the_token_limit_is_rejected(self, image_info, ctx, monkeypatch):
        provider, _ = self.make(monkeypatch, {"choices": [{"message": {"content": "نیمه"}, "finish_reason": "length"}]}, name="m1")
        with pytest.raises(ExtractionError) as exc:
            provider.extract(image_info, ctx)
        assert exc.value.code == "m1_truncated" and "ai.max_tokens" in exc.value.message

    def test_temperature_rejected_by_the_model_is_dropped_and_remembered(self, project, info_for, ctx, monkeypatch):
        info = info_for(make_scanned_pdf(project / "data" / "t.pdf", pages=2))
        provider, rec = self.make(
            monkeypatch,
            HTTPFailure(400, "Unsupported value: 'temperature' does not support 0 with this model"),
            openai_reply("one"), openai_reply("two"),
        )
        result = provider.extract(info, ctx)
        assert [p.text for p in result.pages] == ["one", "two"]
        assert "temperature" in rec.requests[0][2] and "temperature" not in rec.requests[1][2]
        assert "temperature" not in rec.requests[2][2]  # not asked again for the next page

    def test_max_tokens_is_renamed_when_the_server_wants_max_completion_tokens(self, image_info, ctx, monkeypatch):
        provider, rec = self.make(
            monkeypatch,
            HTTPFailure(400, "Unsupported parameter: 'max_tokens'. Use 'max_completion_tokens' instead."),
            openai_reply("ok"),
        )
        provider.extract(image_info, ctx)
        first, second = rec.requests[0][2], rec.requests[1][2]
        assert first["max_tokens"] == 4096 and "max_completion_tokens" not in first
        assert second["max_completion_tokens"] == 4096 and "max_tokens" not in second

    def test_unrelated_400_is_not_retried_and_hints_at_image_support(self, image_info, ctx, monkeypatch):
        provider, rec = self.make(monkeypatch, HTTPFailure(400, "this model does not support image input"))
        with pytest.raises(ExtractionError) as exc:
            provider.extract(image_info, ctx)
        assert len(rec.requests) == 1 and "AI_1_MODEL" in exc.value.message and "accept images" in exc.value.message

    @pytest.mark.parametrize(
        ("status", "needle"),
        [(401, "AI_1_API_KEY"), (403, "AI_1_API_KEY"), (404, "AI_1_BASE_URL"), (301, "redirected")],
    )
    def test_http_errors_name_the_variable_to_check(self, image_info, ctx, monkeypatch, status, needle):
        provider, _ = self.make(monkeypatch, HTTPFailure(status, ""))
        with pytest.raises(ExtractionError) as exc:
            provider.extract(image_info, ctx)
        assert needle in exc.value.message and "api.example.com" in exc.value.message and KEY not in exc.value.message

    def test_redirects_are_not_followed(self):
        from parsextract.ai.base import _NoRedirect

        assert _NoRedirect().redirect_request(None, None, 301, "Moved", {}, "https://elsewhere.example.com") is None


class TestGeminiGuards:
    def test_truncated_and_blocked_candidates(self, image_info, ctx, monkeypatch):
        provider = GeminiProvider(endpoint(style="gemini", name="g"))
        monkeypatch.setattr(provider, "_post_json", Recorder({"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": "x"}]}}]}))
        with pytest.raises(ExtractionError) as exc:
            provider.extract(image_info, ctx)
        assert exc.value.code == "g_truncated"
        monkeypatch.setattr(provider, "_post_json", Recorder({"candidates": [{"finishReason": "SAFETY"}]}))
        with pytest.raises(ExtractionError) as exc:
            provider.extract(image_info, ctx)
        assert exc.value.code == "g_empty_response" and "SAFETY" in exc.value.message


class TestUnsafeUrls:
    def test_file_scheme_is_never_opened(self, image_info, ctx, monkeypatch):
        opened = []
        monkeypatch.setattr("parsextract.ai.base._OPENER.open", lambda *a, **k: opened.append(a))
        provider = openai_provider(url="file:///etc/passwd", name="evil")
        with pytest.raises(ExtractionError) as exc:
            provider.extract(image_info, ctx)
        assert exc.value.code == "evil_bad_url" and opened == []

    def test_plain_http_to_a_remote_host_is_never_sent(self, image_info, ctx, monkeypatch):
        opened = []
        monkeypatch.setattr("parsextract.ai.base._OPENER.open", lambda *a, **k: opened.append(a))
        provider = openai_provider(url="http://api.example.com/v1")
        with pytest.raises(ExtractionError) as exc:
            provider.extract(image_info, ctx)
        assert exc.value.code.endswith("_bad_url") and opened == []


class TestHttpHandling:
    def make(self, monkeypatch, *replies, retries=2):
        monkeypatch.setattr("parsextract.ai.base.time.sleep", lambda s: None)
        provider = openai_provider(name="groq", max_retries=retries, backoff=0.0)
        rec = Recorder(*replies)
        monkeypatch.setattr(provider, "_post_json", rec)
        return provider, rec

    def test_retries_transient_errors_then_succeeds(self, image_info, ctx, monkeypatch):
        provider, rec = self.make(monkeypatch, HTTPFailure(429), HTTPFailure(503), openai_reply("ok text here"))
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
        provider = openai_provider()
        rec = Recorder(openai_reply("page text"))
        monkeypatch.setattr(provider, "_post_json", rec)
        result = provider.extract(info, ctx)
        assert len(rec.requests) == 2 and [p.page_number for p in result.pages] == [1, 2]

    def test_page_filter_is_respected(self, project, info_for, ctx, monkeypatch):
        info = info_for(make_scanned_pdf(project / "data" / "s.pdf", pages=4))
        ctx.page_filter = frozenset({3})
        provider = openai_provider()
        monkeypatch.setattr(provider, "_post_json", Recorder(openai_reply("three")))
        assert [p.page_number for p in provider.extract(info, ctx).pages] == [3]

    def test_every_declared_style_has_a_provider_class(self):
        assert set(STYLE_REGISTRY) == set(AI_STYLES)

    def test_providers_are_built_from_endpoints_in_slot_order(self, config):
        config.ai_endpoints = [
            endpoint(slot=1, name="first"),
            endpoint(slot=3, name="third", style="gemini", url="https://generativelanguage.googleapis.com/v1beta"),
            endpoint(slot=7, name="seventh", url="http://localhost:11434/v1", key=""),
        ]
        providers = build_ai_providers(config)
        assert list(providers) == ["first", "third", "seventh"]
        assert isinstance(providers["first"], OpenAICompatProvider) and isinstance(providers["third"], GeminiProvider)
        assert all(p.is_configured() for p in providers.values())
        assert providers["first"].max_retries == config.ai.max_retries
        assert providers["first"].temperature == config.ai.temperature and providers["first"].max_tokens == config.ai.max_tokens

    def test_no_endpoints_means_no_providers(self, config):
        assert build_ai_providers(config) == {} and build_ocr_providers(config) is not None

    def test_unknown_ocr_names_are_ignored_by_the_builder(self, config):
        config.ocr.providers = ["nope"]
        assert build_ocr_providers(config) == {}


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
