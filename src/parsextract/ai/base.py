"""Shared machinery for online AI providers (plain HTTPS via the standard library).

Subclasses implement only request/response shaping. `_post_json` is the single network
entry point, which is what tests replace with a mock.
"""

from __future__ import annotations

import base64
import io
import json
import time
import urllib.error
import urllib.request
from typing import Any, Optional

from parsextract.core.ai_endpoints import AIEndpoint
from parsextract.core.exceptions import ExtractionError, SecurityError
from parsextract.core.models import ExtractionContext, ExtractionResult, FileInfo, PageContent
from parsextract.core.security import redact, validate_endpoint_url
from parsextract.extractors.image import load_page_images

PROMPT = """
You are a high-accuracy OCR transcription engine specialized in Persian (Farsi) documents.

Your task is to transcribe all visible text from the provided document page
with maximum fidelity to the original image.

STRICT LANGUAGE AND SCRIPT RULES:
1. The primary language of this document is Persian (Farsi).
2. Transcribe Persian words exclusively in Persian script.
3. NEVER transliterate Persian words into Latin characters.
4. NEVER translate Persian words into English or any other language.
5. NEVER replace Persian words with English equivalents, even if the
   English equivalent seems more familiar or contextually appropriate.
6. Do not generate English words unless they are explicitly visible
   in the original document.
7. Preserve genuinely English text, technical terms, URLs, email
   addresses, and Latin abbreviations only when they are visibly present.
8. Do not assume that a Persian word is English simply because
   its spelling or visual appearance is unclear.

TRANSCRIPTION RULES:
1. Reproduce all visible text exactly as it appears.
2. Preserve the original wording, spelling, and language.
3. Do not translate, paraphrase, summarize, rewrite, or correct errors.
4. Preserve numbers, dates, mathematical expressions, and punctuation.
5. Preserve paragraph boundaries and reading order.
6. Preserve headings, labels, table contents, and list items.
7. Use Persian characters (ی and ک) when transcribing Persian text.
8. Do not invent missing or unreadable content.
9. If a character or word is genuinely unreadable, do not guess
   or replace it with a plausible word.

OUTPUT RULES:
- Return only the extracted text.
- Do not include explanations, comments, markdown, or code blocks.
- Do not mention OCR or describe the document.
- If the page contains no readable text, return an empty response.

IMPORTANT:
Accuracy is more important than fluency.
Faithful visual transcription is more important than grammatical correctness.
Never improve or reinterpret the original text.
"""

_RETRYABLE = {408, 429, 500, 502, 503, 504}


class HTTPFailure(Exception):
    def __init__(self, status: int, body: str = "") -> None:
        super().__init__(f"HTTP {status}")
        self.status = status
        self.body = body


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect on an API call means the base URL is wrong; following it could also resend the key."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


class BaseAIProvider:
    """One configured AI endpoint (see core/ai_endpoints.py) speaking one API style.

    Company and model names never appear in code: the URL, key and model come from the endpoint,
    the request/response shape from the subclass for its `style`.
    """

    style = ""

    def __init__(
        self,
        endpoint: AIEndpoint,
        max_retries: int = 2,
        backoff: float = 1.0,
        temperature: Optional[float] = 0.0,
        max_tokens: Optional[int] = 4096,
    ) -> None:
        self.endpoint = endpoint
        self.name = endpoint.name
        self.model = endpoint.model
        self._api_key = endpoint.api_key
        self.max_retries = max_retries
        self.backoff = backoff
        self.temperature = temperature
        self.max_tokens = max_tokens

    # -- interface --------------------------------------------------------------------
    def is_configured(self) -> bool:
        return self.endpoint.is_complete()

    def extract(self, info: FileInfo, ctx: ExtractionContext) -> ExtractionResult:
        if not self.is_configured():
            raise ExtractionError("ai_not_configured", f"{self.name}: API key or model is not set")
        started = time.monotonic()
        limit = ctx.config.ai.max_pages
        if ctx.page_filter is None:
            # The whole document is requested. Sending only the first `limit` pages can never
            # pass the "all expected pages" check, so refuse before spending any request.
            wanted = info.page_count or 1
            if wanted > limit:
                raise ExtractionError(
                    "ai_page_limit",
                    f"{self.name}: the document has {wanted} pages but ai.max_pages is {limit}; no page was "
                    f"sent. Raise ai.max_pages to at least {wanted} or split the document.",
                )
        # With a page filter (only pages that local extraction left empty) the rest of the
        # document is already present, so a partial AI pass is still useful: cap it at `limit`.
        pages: list[PageContent] = []
        calls = 0
        for count, item in enumerate(load_page_images(info, ctx, dpi=min(ctx.config.ocr.dpi, 200)), start=1):
            if count > limit:
                break
            text = self._request_text(self._encode(item.image), ctx.timeout)
            calls += 1
            pages.append(PageContent(item.page_number, text.strip(), None, "ai"))
        return ExtractionResult(
            pages=pages,
            method="ai",
            provider=f"{self.endpoint.host}/{self.model}",
            api_calls=calls,
            duration_ms=int((time.monotonic() - started) * 1000),
        )

    # -- to be provided by subclasses -----------------------------------------------------
    def _build_request(self, image_b64: str) -> tuple[str, dict[str, str], dict[str, Any]]:
        raise NotImplementedError

    def _parse_response(self, data: dict[str, Any]) -> str:
        raise NotImplementedError

    def _truncated(self) -> ExtractionError:
        return ExtractionError(
            f"{self.name}_truncated",
            f"{self.name}: the reply was cut at the token limit, so the page would be incomplete; "
            "raise ai.max_tokens (or use a model with a larger output limit)",
        )

    # -- internals --------------------------------------------------------------------
    @staticmethod
    def _encode(image: Any) -> str:
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return base64.b64encode(buffer.getvalue()).decode("ascii")

    def _request_text(self, image_b64: str, timeout: float) -> str:
        url, headers, payload = self._build_request(image_b64)
        attempt = 0
        while True:
            try:
                data = self._post_json(url, headers, payload, timeout)
                return self._parse_response(data)
            except HTTPFailure as exc:
                if exc.status in _RETRYABLE and attempt < self.max_retries:
                    attempt += 1
                    time.sleep(self.backoff * (2 ** (attempt - 1)))
                    continue
                if exc.status == 400 and self._adapt_after_rejection(payload, exc.body):
                    continue  # the server refused one optional parameter; resend without it
                detail = redact(exc.body[:200], [self._api_key])
                message = f"{self.name} ({self.endpoint.host}) request failed (HTTP {exc.status}): {self._hint(exc.status)} {detail}"
                raise ExtractionError(f"{self.name}_http_{exc.status}", message.strip()) from None
            except (TimeoutError, urllib.error.URLError) as exc:
                if attempt < self.max_retries:
                    attempt += 1
                    time.sleep(self.backoff * (2 ** (attempt - 1)))
                    continue
                raise ExtractionError(f"{self.name}_network", f"{self.name}: {type(exc).__name__}") from None

    def _adapt_after_rejection(self, payload: dict[str, Any], body: str) -> bool:
        """Adjust `payload` (and remember it for later pages) after a 400 that names an optional
        parameter. Return True if something changed, so the same request is sent again."""
        return False

    def _hint(self, status: int) -> str:
        """What usually causes this HTTP status, in terms of the user's own .env variables."""
        ep = self.endpoint
        if status in (401, 403):
            return f"the key was rejected or has no access to this model (check {ep.var('API_KEY')})."
        if status == 404:
            return f"wrong URL or model name (check {ep.var('BASE_URL')} and {ep.var('MODEL')})."
        if 300 <= status < 400:
            return f"the server redirected the request; {ep.var('BASE_URL')} probably lacks a path such as /v1."
        if status == 400:
            return f"the request was refused; the model ({ep.var('MODEL')}) may not accept images."
        if status == 429:
            return "rate limit reached."
        return ""

    def _post_json(self, url: str, headers: dict[str, str], payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        try:
            validate_endpoint_url(url)  # urllib would also open file:// and ftp:// URLs
        except SecurityError as exc:
            raise ExtractionError(f"{self.name}_bad_url", f"{self.name}: {exc}") from None
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json", **headers}, method="POST")
        try:
            with _OPENER.open(request, timeout=timeout) as response:  # noqa: S310 - scheme validated above
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise HTTPFailure(exc.code, exc.read().decode("utf-8", "replace")) from None
        except json.JSONDecodeError as exc:
            raise ExtractionError(f"{self.name}_bad_response", "response was not valid JSON") from exc
