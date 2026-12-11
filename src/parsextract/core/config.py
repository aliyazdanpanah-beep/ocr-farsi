"""Configuration loading.

Priority (high -> low): CLI overrides > config file (TOML) > environment/.env > defaults.
AI endpoints (URL, API key, model) come only from the environment / .env (AI_<n>_*), never from the TOML file.
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Mapping, Optional

from parsextract.core.ai_endpoints import AIEndpoint, legacy_ai_variables, parse_ai_endpoints
from parsextract.core.exceptions import ConfigError
from parsextract.ocr.bina_model import READERS as BINA_READERS


@dataclass
class PathsConfig:
    data_dir: str = "data"
    output_dir: str = "output"
    logs_dir: str = "logs"


@dataclass
class ExtractionConfig:
    languages: list[str] = field(default_factory=lambda: ["fa"])
    max_file_size_mb: int = 200
    max_pages: int = 2000
    timeout_seconds: float = 120.0


@dataclass
class OCRConfig:
    providers: list[str] = field(default_factory=lambda: ["tesseract"])
    dpi: int = 300
    compute_confidence: bool = False
    # Bina 0.4 Microscopy (optional, CC BY-NC 4.0: non-commercial use only). Used when "bina" is in
    # `providers` or `--bina` is given; see docs/bina.md.
    bina_model_dir: str = "models/bina"
    bina_reader: str = "reader.onnx"  # or reader.int8.onnx (faster, slightly less accurate)
    bina_single: bool = False  # main detector only: about 2x faster, weaker on tables
    bina_threads: int = 4


@dataclass
class AIConfig:
    enabled: bool = False
    max_pages: int = 20
    temperature: float = 0.0  # transcription should be deterministic
    max_tokens: int = 4096  # per page; a reply that hits this limit is rejected, not accepted truncated
    max_retries: int = 2
    retry_backoff_seconds: float = 1.0
    ai_only: bool = False  # when True, skip native/OCR and use AI providers only


@dataclass
class ValidationConfig:
    min_chars: int = 20
    min_page_chars: int = 10
    max_empty_page_ratio: float = 0.3
    max_invalid_char_ratio: float = 0.02
    require_persian: bool = False
    min_persian_ratio: float = 0.3


@dataclass
class NormalizeConfig:
    spacing: str = "rules"  # off | rules | segment


LEXICON_LEARN_FORMATS = ("pdf", "docx", "xlsx", "pptx", "txt", "md", "csv")


@dataclass
class LexiconConfig:
    """Learned Persian dictionary used to report how much of an extraction is real vocabulary."""

    enabled: bool = True
    path: str = "lexicon/lexicon.sqlite"
    # Only text that was read natively from these formats feeds the dictionary. OCR and AI output
    # is never learned (images are not accepted here), so recognition errors cannot enter it.
    learn_from: list[str] = field(default_factory=lambda: ["docx", "xlsx", "txt", "md"])
    min_count: int = 2  # a word is trusted after this many occurrences (keeps typos out)
    min_words: int = 2000  # below this dictionary size the percentage is marked unreliable


@dataclass
class LoggingConfig:
    level: str = "INFO"


@dataclass
class Config:
    paths: PathsConfig = field(default_factory=PathsConfig)
    extraction: ExtractionConfig = field(default_factory=ExtractionConfig)
    ocr: OCRConfig = field(default_factory=OCRConfig)
    ai: AIConfig = field(default_factory=AIConfig)
    validation: ValidationConfig = field(default_factory=ValidationConfig)
    normalize: NormalizeConfig = field(default_factory=NormalizeConfig)
    lexicon: LexiconConfig = field(default_factory=LexiconConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    ai_endpoints: list[AIEndpoint] = field(default_factory=list)  # from .env, in fallback order
    legacy_ai_variables: list[str] = field(default_factory=list)  # old GROQ_API_KEY-style names still set
    base_dir: Path = field(default_factory=Path.cwd)

    def _resolve(self, p: str) -> Path:
        path = Path(p).expanduser()
        return path if path.is_absolute() else (self.base_dir / path)

    @property
    def data_path(self) -> Path:
        return self._resolve(self.paths.data_dir)

    @property
    def output_path(self) -> Path:
        return self._resolve(self.paths.output_dir)

    @property
    def logs_path(self) -> Path:
        return self._resolve(self.paths.logs_dir)

    @property
    def bina_model_path(self) -> Path:
        return self._resolve(self.ocr.bina_model_dir)

    @property
    def lexicon_path(self) -> Path:
        return self._resolve(self.lexicon.path)

    @property
    def secrets(self) -> list[str]:
        return [e.api_key for e in self.ai_endpoints if e.api_key]


_SECTIONS = ("paths", "extraction", "ocr", "ai", "validation", "normalize", "lexicon", "logging")

SPACING_MODES = ("off", "rules", "segment")

# env var -> (section, key, type)
_ENV_MAP: dict[str, tuple[str, str, type]] = {
    "PARSEXTRACT_DATA_DIR": ("paths", "data_dir", str),
    "PARSEXTRACT_OUTPUT_DIR": ("paths", "output_dir", str),
    "PARSEXTRACT_LOGS_DIR": ("paths", "logs_dir", str),
    "PARSEXTRACT_LOG_LEVEL": ("logging", "level", str),
    "PARSEXTRACT_AI_ENABLED": ("ai", "enabled", bool),
    "PARSEXTRACT_SPACING": ("normalize", "spacing", str),
    "PARSEXTRACT_BINA_DIR": ("ocr", "bina_model_dir", str),
}

_REMOVED_OPTIONS = {
    ("ai", "providers"): (
        "option 'ai.providers' was removed: declare AI models as numbered endpoints in .env "
        "(AI_1_BASE_URL, AI_1_API_KEY, AI_1_MODEL, then AI_2_* ...); their order is the fallback order "
        "(see docs/ai-endpoints.md)"
    ),
}


def _parse_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off", ""}:
        return False
    raise ConfigError(f"cannot interpret {value!r} as a boolean")


_INLINE_COMMENT = re.compile(r"\s+#.*$")


def _parse_env_value(raw: str) -> str:
    """Value part of a `KEY=value` line.

    A quoted value ends at its closing quote (a trailing comment is ignored and a `#` inside the
    quotes is kept). An unquoted value ends at the first ` #`, like in common dotenv readers.
    """
    value = raw.strip()
    if value[:1] in ("'", '"'):
        end = value.find(value[0], 1)
        if end != -1:
            return value[1:end]
    return _INLINE_COMMENT.sub("", value).strip()


def load_dotenv(path: Path, environ: dict[str, str]) -> None:
    """Minimal .env reader. Existing environment variables always win."""
    if not path.is_file():
        return
    # utf-8-sig: a BOM (added by some Windows editors) would otherwise glue itself to the first key.
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        value = _parse_env_value(value)
        if key and key not in environ and value != "":
            environ[key] = value


def _apply_section(section_obj: Any, values: Mapping[str, Any], name: str, origin: str) -> None:
    valid = {f.name: f for f in fields(section_obj)}
    for key, value in values.items():
        if key not in valid:
            raise ConfigError(_REMOVED_OPTIONS.get((name, key)) or f"unknown option '{name}.{key}' in {origin}")
        current = getattr(section_obj, key)
        try:
            if isinstance(current, bool):
                value = _parse_bool(value)
            elif isinstance(current, (int, float)):
                if isinstance(value, bool):  # `dpi = true` must not silently become 1
                    raise TypeError("a boolean is not a number")
                value = int(value) if isinstance(current, int) else float(value)
            elif isinstance(current, list):
                if isinstance(value, str):
                    value = [v.strip() for v in value.split(",") if v.strip()]
                value = [str(v) for v in value]
            else:
                value = str(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"invalid value for '{name}.{key}' in {origin}: {value!r}") from exc
        setattr(section_obj, key, value)


def _apply_mapping(config: Config, data: Mapping[str, Any], origin: str) -> None:
    for name, values in data.items():
        if name not in _SECTIONS:
            raise ConfigError(f"unknown section '[{name}]' in {origin}")
        if not isinstance(values, Mapping):
            raise ConfigError(f"section '[{name}]' in {origin} must be a table")
        _apply_section(getattr(config, name), values, name, origin)


def load_config(
    base_dir: Optional[Path] = None,
    config_file: Optional[Path] = None,
    overrides: Optional[Mapping[str, Mapping[str, Any]]] = None,
    environ: Optional[dict[str, str]] = None,
) -> Config:
    """Build a Config. `overrides` is a nested dict, e.g. {"ai": {"enabled": True}}.

    `environ` defaults to a *copy* of os.environ (plus values from base_dir/.env), so
    loading configuration never mutates the process environment.
    """
    base = Path(base_dir) if base_dir else Path.cwd()
    env: dict[str, str] = dict(os.environ) if environ is None else dict(environ)
    load_dotenv(base / ".env", env)

    config = Config(base_dir=base)

    # 1) environment
    env_values: dict[str, dict[str, Any]] = {}
    for var, (section, key, _type) in _ENV_MAP.items():
        if env.get(var):
            env_values.setdefault(section, {})[key] = env[var]
    _apply_mapping(config, env_values, "environment")
    config.ai_endpoints = parse_ai_endpoints(env)
    config.legacy_ai_variables = legacy_ai_variables(env)

    # 2) config file
    file_path = Path(config_file) if config_file else base / "config" / "parsextract.toml"
    if config_file and not file_path.is_file():
        raise ConfigError(f"config file not found: {file_path}")
    if file_path.is_file():
        try:
            data = tomllib.loads(file_path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"invalid TOML in {file_path}: {exc}") from exc
        _apply_mapping(config, data, str(file_path))

    # 3) explicit overrides (CLI)
    if overrides:
        _apply_mapping(config, overrides, "command line")

    _validate(config)
    return config


def _validate(config: Config) -> None:
    level = config.logging.level.upper()
    if level not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
        raise ConfigError(f"logging.level must be DEBUG/INFO/WARNING/ERROR, got {config.logging.level!r}")
    config.logging.level = level
    v = config.validation
    for name in ("max_empty_page_ratio", "max_invalid_char_ratio", "min_persian_ratio"):
        if not 0.0 <= getattr(v, name) <= 1.0:
            raise ConfigError(f"validation.{name} must be between 0 and 1")
    if config.extraction.max_file_size_mb <= 0 or config.extraction.max_pages <= 0:
        raise ConfigError("extraction limits must be positive")
    positive = {
        "extraction.timeout_seconds": config.extraction.timeout_seconds,
        "ocr.dpi": config.ocr.dpi,
        "ai.max_pages": config.ai.max_pages,  # 0 would switch AI off silently; use ai.enabled instead
        "ai.max_tokens": config.ai.max_tokens,
        "ocr.bina_threads": config.ocr.bina_threads,
    }
    for name, number in positive.items():
        if number <= 0:
            raise ConfigError(f"{name} must be greater than 0, got {number!r}")
    non_negative = {
        "ai.max_retries": config.ai.max_retries,
        "ai.retry_backoff_seconds": config.ai.retry_backoff_seconds,
        "validation.min_chars": v.min_chars,
        "validation.min_page_chars": v.min_page_chars,
    }
    for name, number in non_negative.items():
        if number < 0:
            raise ConfigError(f"{name} must not be negative, got {number!r}")
    if config.ocr.bina_reader not in BINA_READERS:
        raise ConfigError(f"ocr.bina_reader must be one of {', '.join(BINA_READERS)}, got {config.ocr.bina_reader!r}")
    if not config.ocr.bina_model_dir.strip():
        raise ConfigError("ocr.bina_model_dir must not be empty")
    if not 0.0 <= config.ai.temperature <= 2.0:
        raise ConfigError(f"ai.temperature must be between 0 and 2, got {config.ai.temperature!r}")
    if config.normalize.spacing not in SPACING_MODES:
        raise ConfigError(
            "normalize.spacing must be one of " + ", ".join(SPACING_MODES)
        )
    lex = config.lexicon
    if lex.min_count < 1:
        raise ConfigError(f"lexicon.min_count must be at least 1, got {lex.min_count!r}")
    if lex.min_words < 0:
        raise ConfigError(f"lexicon.min_words must not be negative, got {lex.min_words!r}")
    lex.learn_from = [f.strip().lower() for f in lex.learn_from]
    bad = [f for f in lex.learn_from if f not in LEXICON_LEARN_FORMATS]
    if bad:
        raise ConfigError(
            f"lexicon.learn_from has unsupported format(s): {', '.join(bad)} "
            f"(allowed: {', '.join(LEXICON_LEARN_FORMATS)}; images are never learned)"
        )
    if not lex.path.strip():
        raise ConfigError("lexicon.path must not be empty")
