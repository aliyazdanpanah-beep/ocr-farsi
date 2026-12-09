"""`doctor`: one synthetic image per endpoint; ok / warn / fail with the reason."""

import io

import pytest

from parsextract.ai.base import HTTPFailure
from parsextract.ai.doctor import PROBE_TEXT, check_endpoint, make_probe_image, run_doctor
from test_providers import Recorder, endpoint, openai_provider, openai_reply


@pytest.fixture
def probe():
    return make_probe_image()


def test_probe_image_is_a_real_picture_with_ink(probe):
    from PIL import Image

    buffer = io.BytesIO()
    probe.save(buffer, format="PNG")
    again = Image.open(io.BytesIO(buffer.getvalue())).convert("L")
    assert again.size[0] > 200 and again.size[1] > 40
    assert again.getextrema()[0] < 80  # dark text exists on the white canvas


def check(monkeypatch, probe, reply, **kwargs):
    provider = openai_provider(max_retries=0, backoff=0.0, **kwargs)
    monkeypatch.setattr(provider, "_post_json", Recorder(reply))
    return check_endpoint(provider, probe, 5)


def test_ok_when_the_probe_text_is_read(monkeypatch, probe):
    result = check(monkeypatch, probe, openai_reply(" parsextract   2468 "))
    assert result.level == "ok" and result.host == "api.example.com" and result.name == "ai1"


@pytest.mark.parametrize(("text", "needle"), [("", "empty"), ("I cannot see an image", "did not read")])
def test_warn_when_the_model_answers_without_reading_the_image(monkeypatch, probe, text, needle):
    result = check(monkeypatch, probe, openai_reply(text))
    assert result.level == "warn" and needle in result.message


def test_fail_explains_the_http_error_without_the_key(monkeypatch, probe):
    result = check(monkeypatch, probe, HTTPFailure(401, "bad key sk-test-key-0123456789abcdef"))
    assert result.level == "fail" and "AI_1_API_KEY" in result.message and "sk-test" not in result.message


def test_run_doctor_checks_every_endpoint_in_order(config, monkeypatch):
    config.ai_endpoints = [endpoint(slot=1, name="a"), endpoint(slot=2, name="b", url="http://localhost:1/v1", key="")]
    seen = []

    def fake(self, url, headers, payload, timeout):
        seen.append((self.name, url))
        return openai_reply(PROBE_TEXT)

    monkeypatch.setattr("parsextract.ai.base.BaseAIProvider._post_json", fake)
    checks = run_doctor(config)
    assert [(c.name, c.level) for c in checks] == [("a", "ok"), ("b", "ok")]
    assert seen == [("a", "https://api.example.com/v1/chat/completions"), ("b", "http://localhost:1/v1/chat/completions")]
