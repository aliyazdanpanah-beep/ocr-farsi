from pathlib import Path

import pytest

from parsextract.core.config import load_config, load_dotenv
from parsextract.core.exceptions import ConfigError, SecurityError
from parsextract.core.security import REDACTED, ensure_within, redact


class TestSecurity:
    def test_ensure_within_accepts_child(self, tmp_path: Path):
        child = tmp_path / "a" / "b.txt"
        child.parent.mkdir()
        child.write_text("x")
        assert ensure_within(tmp_path, child) == child.resolve()

    def test_ensure_within_blocks_traversal(self, tmp_path: Path):
        with pytest.raises(SecurityError):
            ensure_within(tmp_path / "data", tmp_path / "data" / ".." / "secret.txt")

    def test_ensure_within_blocks_symlink_escape(self, tmp_path: Path):
        outside = tmp_path / "outside.txt"
        outside.write_text("secret")
        data = tmp_path / "data"
        data.mkdir()
        (data / "link.txt").symlink_to(outside)
        with pytest.raises(SecurityError):
            ensure_within(data, data / "link.txt")

    @pytest.mark.parametrize(
        "text",
        [
            "failed with key sk-abcdefghijklmnop1234",
            "url ?key=AIzaSyA1234567890abcdefghijkl",
            "Authorization: Bearer abcdef123456",
            "api_key=hunter2hunter2",
        ],
    )
    def test_redact_patterns(self, text: str):
        out = redact(text)
        assert REDACTED in out
        assert "abcdefghijklmnop1234" not in out and "hunter2" not in out

    def test_redact_exact_secret(self):
        assert "topsecret99" not in redact("oops topsecret99 leaked", ["topsecret99"])


class TestConfigPriority:
    def test_defaults(self, tmp_path: Path):
        cfg = load_config(tmp_path, environ={})
        assert cfg.paths.data_dir == "data" and cfg.ai.enabled is False
        assert cfg.api_keys == {} and cfg.model_names == {}
        assert cfg.data_path == tmp_path / "data"

    def test_env_overrides_default(self, tmp_path: Path):
        cfg = load_config(tmp_path, environ={"PARSEXTRACT_DATA_DIR": "inbox", "PARSEXTRACT_AI_ENABLED": "true"})
        assert cfg.paths.data_dir == "inbox" and cfg.ai.enabled is True

    def test_file_overrides_env(self, tmp_path: Path):
        (tmp_path / "config").mkdir()
        (tmp_path / "config" / "parsextract.toml").write_text('[paths]\ndata_dir = "from_file"\n')
        cfg = load_config(tmp_path, environ={"PARSEXTRACT_DATA_DIR": "from_env"})
        assert cfg.paths.data_dir == "from_file"

    def test_cli_overrides_file(self, tmp_path: Path):
        (tmp_path / "config").mkdir()
        (tmp_path / "config" / "parsextract.toml").write_text('[paths]\ndata_dir = "from_file"\n')
        cfg = load_config(tmp_path, overrides={"paths": {"data_dir": "from_cli"}}, environ={})
        assert cfg.paths.data_dir == "from_cli"

    def test_unknown_option_is_an_error(self, tmp_path: Path):
        with pytest.raises(ConfigError, match="unknown option"):
            load_config(tmp_path, overrides={"ai": {"enabeld": True}}, environ={})

    def test_unknown_section_is_an_error(self, tmp_path: Path):
        with pytest.raises(ConfigError, match="unknown section"):
            load_config(tmp_path, overrides={"nope": {}}, environ={})

    def test_missing_explicit_config_file(self, tmp_path: Path):
        with pytest.raises(ConfigError, match="not found"):
            load_config(tmp_path, config_file=tmp_path / "missing.toml", environ={})

    def test_bad_value_type(self, tmp_path: Path):
        with pytest.raises(ConfigError):
            load_config(tmp_path, overrides={"extraction": {"max_pages": "many"}}, environ={})

    def test_validation_range(self, tmp_path: Path):
        with pytest.raises(ConfigError):
            load_config(tmp_path, overrides={"validation": {"max_empty_page_ratio": 2}}, environ={})

    def test_api_keys_come_from_environment_only(self, tmp_path: Path):
        cfg = load_config(tmp_path, environ={"GROQ_API_KEY": "sk-test-123456789012"})
        assert cfg.api_keys == {"groq": "sk-test-123456789012"}
        assert "sk-test" not in repr(cfg)  # keys must not appear in repr/logs

    def test_all_api_keys_loaded_from_env(self, tmp_path: Path):
        cfg = load_config(
            tmp_path,
            environ={
                "GROQ_API_KEY": "sk-groq-123456789012",
                "OPENROUTER_API_KEY": "sk-or-123456789012",
                "OPENAI_API_KEY": "sk-openai-123456789012",
                "GEMINI_API_KEY": "AIza-gemini-123456789012",
            },
        )
        assert cfg.api_keys == {
            "groq": "sk-groq-123456789012",
            "nemotron": "sk-or-123456789012",
            "openai": "sk-openai-123456789012",
            "gemini": "AIza-gemini-123456789012",
        }

    def test_models_come_from_environment_only(self, tmp_path: Path):
        cfg = load_config(tmp_path, environ={"GROQ_MODEL": "g"})
        assert cfg.model_names == {"groq": "g"}

    def test_all_models_loaded_from_env(self, tmp_path: Path):
        cfg = load_config(
            tmp_path,
            environ={
                "GROQ_MODEL": "g",
                "NEMOTRON_MODEL": "n",
                "OPENAI_MODEL": "o",
                "GEMINI_MODEL": "gm",
            },
        )
        assert cfg.model_names == {"groq": "g", "nemotron": "n", "openai": "o", "gemini": "gm"}

    def test_dotenv_loads_all_provider_models(self, tmp_path: Path):
        (tmp_path / ".env").write_text(
            "GROQ_MODEL=g-dotenv\n"
            "NEMOTRON_MODEL=n-dotenv\n"
            "OPENAI_MODEL=o-dotenv\n"
            "GEMINI_MODEL=gm-dotenv\n"
        )
        cfg = load_config(tmp_path, environ={})
        assert cfg.model_names == {
            "groq": "g-dotenv",
            "nemotron": "n-dotenv",
            "openai": "o-dotenv",
            "gemini": "gm-dotenv",
        }

    def test_toml_cannot_set_model_names(self, tmp_path: Path):
        (tmp_path / "config").mkdir()
        (tmp_path / "config" / "parsextract.toml").write_text('[ai]\ngroq_model = "nope"\n')
        with pytest.raises(ConfigError):
            load_config(tmp_path, environ={})

    def test_dotenv_does_not_override_real_env_for_models(self, tmp_path: Path):
        (tmp_path / ".env").write_text("GROQ_MODEL=from-dotenv\nGEMINI_MODEL=gm-dotenv\n")
        cfg = load_config(tmp_path, environ={"GROQ_MODEL": "from-env"})
        assert cfg.model_names == {"groq": "from-env", "gemini": "gm-dotenv"}

    def test_dotenv_loads_all_provider_keys(self, tmp_path: Path):
        (tmp_path / ".env").write_text(
            "GROQ_API_KEY=sk-groq-dotenv\n"
            "OPENROUTER_API_KEY=sk-or-dotenv\n"
            "OPENAI_API_KEY=sk-openai-dotenv\n"
            "GEMINI_API_KEY=AIza-gemini-dotenv\n"
        )
        cfg = load_config(tmp_path, environ={})
        assert cfg.api_keys["groq"] == "sk-groq-dotenv"
        assert cfg.api_keys["nemotron"] == "sk-or-dotenv"
        assert cfg.api_keys["openai"] == "sk-openai-dotenv"
        assert cfg.api_keys["gemini"] == "AIza-gemini-dotenv"

    def test_toml_cannot_set_api_keys(self, tmp_path: Path):
        (tmp_path / "config").mkdir()
        (tmp_path / "config" / "parsextract.toml").write_text('[ai]\napi_key = "sk-nope"\n')
        with pytest.raises(ConfigError):
            load_config(tmp_path, environ={})

    def test_dotenv_does_not_override_real_env(self, tmp_path: Path):
        (tmp_path / ".env").write_text('OPENAI_API_KEY="from-dotenv"\nGEMINI_API_KEY=g-key\n# comment\n')
        env = {"OPENAI_API_KEY": "from-env"}
        load_dotenv(tmp_path / ".env", env)
        assert env["OPENAI_API_KEY"] == "from-env" and env["GEMINI_API_KEY"] == "g-key"

    def test_load_config_does_not_mutate_process_environment(self, tmp_path: Path, monkeypatch):
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        (tmp_path / ".env").write_text("GEMINI_API_KEY=abc12345\n")
        load_config(tmp_path)
        import os

        assert "GEMINI_API_KEY" not in os.environ

    def test_ai_only_defaults_to_false(self, tmp_path: Path):
        cfg = load_config(tmp_path, environ={})
        assert cfg.ai.ai_only is False

    def test_ai_only_cli_override(self, tmp_path: Path):
        cfg = load_config(tmp_path, overrides={"ai": {"ai_only": True}}, environ={})
        assert cfg.ai.ai_only is True

    def test_ai_only_unknown_option_error(self, tmp_path: Path):
        with pytest.raises(ConfigError, match="unknown option"):
            load_config(tmp_path, overrides={"ai": {"ai_onlye": True}}, environ={})

    def test_spacing_defaults_to_rules(self, tmp_path: Path):
        assert load_config(tmp_path, environ={}).normalize.spacing == "rules"

    def test_spacing_priority(self, tmp_path: Path):
        cfg = load_config(tmp_path, environ={"PARSEXTRACT_SPACING": "off"})
        assert cfg.normalize.spacing == "off"
        (tmp_path / "config").mkdir()
        (tmp_path / "config" / "parsextract.toml").write_text('[normalize]\nspacing = "segment"\n')
        cfg = load_config(tmp_path, environ={"PARSEXTRACT_SPACING": "off"})
        assert cfg.normalize.spacing == "segment"
        cfg = load_config(tmp_path, overrides={"normalize": {"spacing": "rules"}}, environ={})
        assert cfg.normalize.spacing == "rules"

    def test_invalid_spacing_mode_is_an_error(self, tmp_path: Path):
        with pytest.raises(ConfigError, match="spacing"):
            load_config(tmp_path, overrides={"normalize": {"spacing": "bogus"}}, environ={})


class TestDotenvParsing:
    def test_utf8_bom_does_not_hide_the_first_key(self, tmp_path: Path):
        (tmp_path / ".env").write_bytes("﻿GROQ_API_KEY=sk-groq-123456789012\nGROQ_MODEL=g\n".encode("utf-8"))
        cfg = load_config(tmp_path, environ={})
        assert cfg.api_keys == {"groq": "sk-groq-123456789012"} and cfg.model_names == {"groq": "g"}

    @pytest.mark.parametrize(
        ("line", "expected"),
        [
            ("GROQ_MODEL=llama-x # free tier", "llama-x"),
            ("GROQ_MODEL=llama-x\t# tab before comment", "llama-x"),
            ('GROQ_MODEL="llama-x" # quoted, then a comment', "llama-x"),
            ("GROQ_MODEL='llama # x'", "llama # x"),  # a # inside quotes belongs to the value
            ("GROQ_MODEL=llama#x", "llama#x"),  # no whitespace before #: not a comment
            ('GROQ_MODEL="llama-x"', "llama-x"),
            ("GROQ_MODEL=llama-x", "llama-x"),
        ],
    )
    def test_inline_comments_and_quotes(self, tmp_path: Path, line: str, expected: str):
        (tmp_path / ".env").write_text(line + "\n", encoding="utf-8")
        assert load_config(tmp_path, environ={}).model_names == {"groq": expected}

    def test_boolean_with_inline_comment(self, tmp_path: Path):
        (tmp_path / ".env").write_text("PARSEXTRACT_AI_ENABLED=true # yes\n", encoding="utf-8")
        assert load_config(tmp_path, environ={}).ai.enabled is True


class TestNumericValidation:
    @pytest.mark.parametrize(
        ("section", "key", "value"),
        [
            ("ocr", "dpi", 0),
            ("ocr", "dpi", -300),
            ("extraction", "timeout_seconds", -1),
            ("extraction", "timeout_seconds", 0),
            ("ai", "max_pages", 0),
            ("ai", "max_retries", -1),
            ("ai", "retry_backoff_seconds", -0.5),
            ("validation", "min_chars", -1),
            ("validation", "min_page_chars", -5),
        ],
    )
    def test_out_of_range_values_are_rejected(self, tmp_path: Path, section: str, key: str, value):
        with pytest.raises(ConfigError, match=f"{section}.{key}"):
            load_config(tmp_path, overrides={section: {key: value}}, environ={})

    @pytest.mark.parametrize(("section", "key"), [("ocr", "dpi"), ("ai", "max_pages"), ("extraction", "timeout_seconds")])
    def test_boolean_is_not_a_number(self, tmp_path: Path, section: str, key: str):
        with pytest.raises(ConfigError, match=key):
            load_config(tmp_path, overrides={section: {key: True}}, environ={})

    def test_zero_is_fine_where_it_is_meaningful(self, tmp_path: Path):
        cfg = load_config(
            tmp_path,
            overrides={"ai": {"max_retries": 0, "retry_backoff_seconds": 0}, "validation": {"min_chars": 0}},
            environ={},
        )
        assert cfg.ai.max_retries == 0 and cfg.validation.min_chars == 0
