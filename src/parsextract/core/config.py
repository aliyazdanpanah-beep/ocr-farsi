"""Configuration loading.

Priority (high -> low): CLI overrides > config file (TOML) > environment/.env > defaults.
API keys and AI model names come only from the environment / .env, never from the TOML file.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Mapping, Optional

from parsextract.core.exceptions import ConfigError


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


@dataclass
class AIConfig:
    enabled: bool = False
    providers: list[str] = field(default_factory=lambda: ["groq", "nemotron"])
    max_pages: int = 20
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
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    api_keys: dict[str, str] = field(default_factory=dict, repr=False)
    model_names: dict[str, str] = field(default_factory=dict)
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
    def secrets(self) -> list[str]:
        return [v for v in self.api_keys.values() if v]


_SECTIONS = ("paths", "extraction", "ocr", "ai", "validation", "normalize", "logging")

SPACING_MODES = ("off", "rules", "segment")

# env var -> (section, key, type)
_ENV_MAP: dict[str, tuple[str, str, type]] = {
    "PARSEXTRACT_DATA_DIR": ("paths", "data_dir", str),
    "PARSEXTRACT_OUTPUT_DIR": ("paths", "output_dir", str),
    "PARSEXTRACT_LOGS_DIR": ("paths", "logs_dir", str),
    "PARSEXTRACT_LOG_LEVEL": ("logging", "level", str),
    "PARSEXTRACT_AI_ENABLED": ("ai", "enabled", bool),
    "PARSEXTRACT_SPACING": ("normalize", "spacing", str),
}

_KEY_ENV = {
    "groq": "GROQ_API_KEY",
    "nemotron": "OPENROUTER_API_KEY",
    "openai": "OPENAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
}

_MODEL_ENV = {
    "groq": "GROQ_MODEL",
    "nemotron": "NEMOTRON_MODEL",
    "openai": "OPENAI_MODEL",
    "gemini": "GEMINI_MODEL",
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


def load_dotenv(path: Path, environ: dict[str, str]) -> None:
    """Minimal .env reader. Existing environment variables always win."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key and key not in environ and value != "":
            environ[key] = value


def _apply_section(section_obj: Any, values: Mapping[str, Any], name: str, origin: str) -> None:
    valid = {f.name: f for f in fields(section_obj)}
    for key, value in values.items():
        if key not in valid:
            raise ConfigError(f"unknown option '{name}.{key}' in {origin}")
        current = getattr(section_obj, key)
        try:
            if isinstance(current, bool):
                value = _parse_bool(value)
            elif isinstance(current, int):
                value = int(value)
            elif isinstance(current, float):
                value = float(value)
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
    for provider, var in _KEY_ENV.items():
        if env.get(var):
            config.api_keys[provider] = env[var]
    for provider, var in _MODEL_ENV.items():
        if env.get(var):
            config.model_names[provider] = env[var]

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
    if config.normalize.spacing not in SPACING_MODES:
        raise ConfigError(
            "normalize.spacing must be one of " + ", ".join(SPACING_MODES)
        )
