"""Output JSON contract (schema_version 1.1) and a dependency-free validator for it."""

from __future__ import annotations

from typing import Any

from parsextract.core.models import DocumentResult, LexiconReport

SCHEMA_VERSION = "1.1"
SUPPORTED_SCHEMA_VERSIONS = {"1.0", SCHEMA_VERSION}


def lexicon_to_dict(report: LexiconReport) -> dict[str, Any]:
    """The optional `lexicon` block. `coverage` is lexical validity (0..1), not accuracy."""
    data: dict[str, Any] = {
        "action": report.action,
        "dictionary_size": report.dictionary_size,
        "tokens": report.tokens,
    }
    if report.action == "evaluated":
        data.update(
            coverage=report.coverage,
            known_tokens=report.known_tokens,
            reliable=report.reliable,
            note=report.note,
            unknown_sample=report.unknown_sample,
            pages=report.pages,
            foreign_letter_ratio=report.foreign_letter_ratio,
        )
    elif report.action == "learned":
        data["new_words"] = report.new_words
    return data


def to_json_dict(result: DocumentResult) -> dict[str, Any]:
    info = result.info
    pages = [
        {
            "page_number": p.page_number,
            "text": p.text,
            "text_raw": p.text_raw if p.text_raw is not None else p.text,
            "confidence": p.confidence,
            "method": p.method,
            "meta": p.meta if p.meta else None,
        }
        for p in result.pages
    ]
    processed = sum(1 for p in result.pages if p.text.strip())
    total = result.total_pages or len(result.pages)
    data = {
        "schema_version": SCHEMA_VERSION,
        "document_id": result.document_id,
        "source": {
            "filename": info.filename,
            "relative_path": info.relative_path,
            "format": info.format,
            "sha256": info.sha256,
        },
        "status": "success" if result.succeeded else "failed",
        "language": result.language,
        "extraction": {
            "method": result.method,
            "provider": result.provider,
            "methods_used": result.methods_used,
            "attempts": [
                {
                    "method": a.method,
                    "provider": a.provider,
                    "status": a.status.value,
                    "reason": a.reason,
                    "duration_ms": a.duration_ms,
                    "internal_quality_score": a.internal_score,
                }
                for a in result.attempts
            ],
        },
        "content": {"pages": pages},
        "metrics": {
            "total_pages": total,
            "processed_pages": processed,
            "failed_pages": max(total - processed, 0),
            "duration_ms": result.duration_ms,
        },
        "errors": result.errors,
    }
    if result.lexicon is not None:
        data["lexicon"] = lexicon_to_dict(result.lexicon)
    return data


class SchemaError(ValueError):
    pass


_TOP_LEVEL = {
    "schema_version": str,
    "document_id": str,
    "source": dict,
    "status": str,
    "extraction": dict,
    "content": dict,
    "metrics": dict,
    "errors": list,
}


def validate_output_dict(data: dict[str, Any]) -> None:
    """Raise SchemaError if `data` does not satisfy the v1.0 contract."""
    for key, expected in _TOP_LEVEL.items():
        if key not in data:
            raise SchemaError(f"missing key: {key}")
        if not isinstance(data[key], expected):
            raise SchemaError(f"key '{key}' must be {expected.__name__}")
    if data["schema_version"] not in SUPPORTED_SCHEMA_VERSIONS:
        raise SchemaError(f"unsupported schema_version {data['schema_version']!r}")
    if data["status"] not in {"success", "failed"}:
        raise SchemaError(f"invalid status {data['status']!r}")
    for key in ("filename", "relative_path", "format", "sha256"):
        if key not in data["source"]:
            raise SchemaError(f"missing source.{key}")
    pages = data["content"].get("pages")
    if not isinstance(pages, list):
        raise SchemaError("content.pages must be a list")
    for page in pages:
        for key in ("page_number", "text", "confidence"):
            if key not in page:
                raise SchemaError(f"page is missing '{key}'")
        if data["schema_version"] == SCHEMA_VERSION and "text_raw" not in page:
            raise SchemaError("page is missing 'text_raw'")
        if not isinstance(page["text"], str):
            raise SchemaError("page text must be a string")
        if "text_raw" in page and page["text_raw"] is not None and not isinstance(page["text_raw"], str):
            raise SchemaError("page text_raw must be a string or null")
        if page["confidence"] is not None and not isinstance(page["confidence"], (int, float)):
            raise SchemaError("page confidence must be a number or null")
        if "meta" in page and page["meta"] is not None and not isinstance(page["meta"], dict):
            raise SchemaError("page meta must be a dict or null")
    for key in ("total_pages", "processed_pages", "failed_pages", "duration_ms"):
        if key not in data["metrics"]:
            raise SchemaError(f"missing metrics.{key}")
    if data["status"] == "failed" and not data["errors"]:
        raise SchemaError("a failed document must carry at least one error")
    if data["status"] == "success" and "attempts" not in data["extraction"]:
        raise SchemaError("extraction.attempts is required")
    lexicon = data.get("lexicon")
    if lexicon is not None:
        if not isinstance(lexicon, dict) or lexicon.get("action") not in {"evaluated", "learned", "already_learned"}:
            raise SchemaError("lexicon.action must be evaluated, learned or already_learned")
        coverage = lexicon.get("coverage")
        if coverage is not None and not (isinstance(coverage, (int, float)) and 0.0 <= coverage <= 1.0):
            raise SchemaError("lexicon.coverage must be a number between 0 and 1 or null")
