"""`parsextract doctor`: try every AI endpoint declared in .env with one tiny synthetic image.

It answers the questions that otherwise only surface in the middle of a real run: is the URL
reachable, is the key accepted, does the model exist and does it read images. No document data is
sent. It does NOT measure Persian quality; that needs a reference set (see docs/ai-endpoints.md).
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any

from parsextract.ai.providers import build_ai_providers
from parsextract.core.config import Config
from parsextract.core.exceptions import ExtractionError

PROBE_TEXT = "ParsExtract 2468"


@dataclass
class EndpointCheck:
    name: str
    host: str
    model: str
    level: str  # ok | warn | fail
    message: str
    duration_ms: int


def make_probe_image() -> Any:
    """A white image with PROBE_TEXT in black, drawn with Pillow's built-in font."""
    from PIL import Image, ImageDraw, ImageFont

    try:
        font = ImageFont.load_default(size=64)  # Pillow >= 10.1
        size, origin, scale = (900, 200), (40, 60), 1
    except TypeError:  # older Pillow only has a tiny bitmap font: draw small, then enlarge
        font = ImageFont.load_default()
        size, origin, scale = (180, 40), (8, 12), 5
    image = Image.new("RGB", size, "white")
    ImageDraw.Draw(image).text(origin, PROBE_TEXT, fill="black", font=font)
    if scale > 1:
        image = image.resize((size[0] * scale, size[1] * scale), Image.NEAREST)
    return image


def _squash(text: str) -> str:
    return re.sub(r"\W+", "", text).lower()


def check_endpoint(provider: Any, image: Any, timeout: float) -> EndpointCheck:
    ep = provider.endpoint
    started = time.monotonic()

    def result(level: str, message: str) -> EndpointCheck:
        return EndpointCheck(ep.name, ep.host, ep.model, level, message, int((time.monotonic() - started) * 1000))

    try:
        reply = provider._request_text(provider._encode(image), timeout)
    except ExtractionError as exc:
        return result("fail", exc.message)
    if _squash(PROBE_TEXT) in _squash(reply):
        return result("ok", "reachable, key accepted, and the model read the test image")
    if not reply.strip():
        return result("warn", "reachable, but the reply was empty (the model may ignore images)")
    return result("warn", f"reachable, but the model did not read the test image correctly (it answered: {reply.strip()[:40]!r})")


def run_doctor(config: Config) -> list[EndpointCheck]:
    image = make_probe_image()
    return [check_endpoint(p, image, config.extraction.timeout_seconds) for p in build_ai_providers(config).values()]
