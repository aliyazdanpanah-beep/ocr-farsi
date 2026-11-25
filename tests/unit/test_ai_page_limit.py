"""ai.max_pages: a whole document above the limit is refused before any request is sent.

Regression: a 25-page PDF with ai.max_pages = 20 used to send 20 requests (per provider), then be
rejected as "20 of 25 expected pages present", so every request was paid for and thrown away.
"""

from __future__ import annotations

import pytest

from helpers import make_image, make_scanned_pdf
from parsextract.ai.providers.groq_provider import GroqProvider
from parsextract.core.exceptions import ExtractionError
from parsextract.core.models import AttemptStatus, DocState
from parsextract.extractors import default_extractors
from parsextract.pipeline.orchestrator import Orchestrator
from parsextract.pipeline.strategy import Registry
from parsextract.reporting.logger import RecordingReporter
from parsextract.validation.quality import QualityValidator
from test_providers import KEY, MODEL, Recorder, groq_reply

REPLY = "این یک متن آزمایشی طولانی برای یک صفحه از سند است"


def provider(monkeypatch, recorder):
    p = GroqProvider(KEY, MODEL, max_retries=0, backoff=0.0)
    monkeypatch.setattr(p, "_post_json", recorder)
    return p


def test_document_above_the_limit_is_refused_without_any_request(project, info_for, ctx, monkeypatch):
    info = info_for(make_scanned_pdf(project / "data" / "big.pdf", pages=5))
    ctx.config.ai.max_pages = 3
    rec = Recorder(groq_reply(REPLY))
    with pytest.raises(ExtractionError) as exc:
        provider(monkeypatch, rec).extract(info, ctx)
    assert exc.value.code == "ai_page_limit" and rec.requests == []
    assert "5 pages" in exc.value.message and "ai.max_pages is 3" in exc.value.message


def test_document_at_the_limit_is_processed_completely(project, info_for, ctx, monkeypatch):
    info = info_for(make_scanned_pdf(project / "data" / "ok.pdf", pages=3))
    ctx.config.ai.max_pages = 3
    rec = Recorder(groq_reply(REPLY))
    result = provider(monkeypatch, rec).extract(info, ctx)
    assert len(rec.requests) == 3 and [p.page_number for p in result.pages] == [1, 2, 3]


def test_single_image_counts_as_one_page(project, info_for, ctx, monkeypatch):
    info = info_for(make_image(project / "data" / "i.png"))
    ctx.config.ai.max_pages = 1
    rec = Recorder(groq_reply(REPLY))
    assert len(provider(monkeypatch, rec).extract(info, ctx).pages) == 1


def test_page_filter_still_allows_a_capped_partial_pass(project, info_for, ctx, monkeypatch):
    info = info_for(make_scanned_pdf(project / "data" / "f.pdf", pages=6))
    ctx.config.ai.max_pages = 2
    ctx.page_filter = frozenset({2, 3, 5})
    rec = Recorder(groq_reply(REPLY))
    result = provider(monkeypatch, rec).extract(info, ctx)
    assert len(rec.requests) == 2 and [p.page_number for p in result.pages] == [2, 3]


def test_ai_only_run_reports_a_clear_failure_and_sends_nothing(project, config, info_for, monkeypatch):
    config.ai.enabled = True
    config.ai.ai_only = True
    config.ai.max_pages = 2
    config.ai.providers = ["groq", "nemotron"]
    rec = Recorder(groq_reply(REPLY))
    groq, nemotron = provider(monkeypatch, rec), provider(monkeypatch, rec)
    registry = Registry(extractors=default_extractors(), ai_providers={"groq": groq, "nemotron": nemotron})
    orch = Orchestrator(config, registry, QualityValidator(config.validation), RecordingReporter())
    result = orch.process_document(info_for(make_scanned_pdf(project / "data" / "big.pdf", pages=4)))
    assert result.status == DocState.FAILED and rec.requests == []
    assert [a.status for a in result.attempts] == [AttemptStatus.ERROR, AttemptStatus.ERROR]
    assert all("ai_page_limit" in a.reason for a in result.attempts)
