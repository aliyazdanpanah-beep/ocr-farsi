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
        assert cfg.ai_endpoints == [] and cfg.secrets == []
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

    def test_ai_endpoints_come_from_environment_only(self, tmp_path: Path):
        cfg = load_config(
            tmp_path,
            environ={
                "AI_2_BASE_URL": "https://openrouter.ai/api/v1", "AI_2_API_KEY": "sk-two-123456789012", "AI_2_MODEL": "b",
                "AI_1_BASE_URL": "https://api.groq.com/openai/v1", "AI_1_API_KEY": "sk-one-123456789012", "AI_1_MODEL": "a",
            },
        )
        assert [(e.slot, e.model, e.base_url) for e in cfg.ai_endpoints] == [
            (1, "a", "https://api.groq.com/openai/v1"), (2, "b", "https://openrouter.ai/api/v1"),
        ]
        assert cfg.secrets == ["sk-one-123456789012", "sk-two-123456789012"]
        assert "sk-one" not in repr(cfg) and "sk-two" not in repr(cfg)  # keys must not appear in repr/logs

    def test_dotenv_loads_endpoint_slots(self, tmp_path: Path):
        (tmp_path / ".env").write_text(
            "AI_1_BASE_URL=https://api.example.com/v1\nAI_1_API_KEY=sk-dotenv-123456789\n"
            "AI_1_MODEL=vendor/model:free # comment\nAI_1_NAME=main\n"
        )
        (ep,) = load_config(tmp_path, environ={}).ai_endpoints
        assert (ep.name, ep.model, ep.api_key, ep.style) == ("main", "vendor/model:free", "sk-dotenv-123456789", "openai")

    def test_real_environment_wins_over_dotenv_for_a_slot_variable(self, tmp_path: Path):
        (tmp_path / ".env").write_text("AI_1_MODEL=from-dotenv\nAI_1_BASE_URL=https://a.example.com/v1\n")
        (ep,) = load_config(tmp_path, environ={"AI_1_MODEL": "from-env"}).ai_endpoints
        assert ep.model == "from-env" and ep.base_url == "https://a.example.com/v1"

    def test_misspelt_slot_variable_is_an_error_even_with_ai_off(self, tmp_path: Path):
        with pytest.raises(ConfigError, match="unknown variable AI_1_BASEURL"):
            load_config(tmp_path, environ={"AI_1_BASEURL": "https://a.example.com"})

    def test_old_variables_are_remembered_but_do_not_create_endpoints(self, tmp_path: Path):
        cfg = load_config(tmp_path, environ={"GROQ_API_KEY": "sk-old-123456789012", "GROQ_MODEL": "g"})
        assert cfg.ai_endpoints == [] and cfg.legacy_ai_variables == ["GROQ_API_KEY", "GROQ_MODEL"]
        assert cfg.secrets == []

    def test_toml_cannot_declare_endpoints_or_keys(self, tmp_path: Path):
        (tmp_path / "config").mkdir()
        (tmp_path / "config" / "parsextract.toml").write_text('[ai]\napi_key = "sk-nope"\n')
        with pytest.raises(ConfigError, match="unknown option"):
            load_config(tmp_path, environ={})

    def test_removed_providers_option_explains_the_replacement(self, tmp_path: Path):
        (tmp_path / "config").mkdir()
        (tmp_path / "config" / "parsextract.toml").write_text('[ai]\nproviders = ["groq"]\n')
        with pytest.raises(ConfigError, match="'ai.providers' was removed.*AI_1_BASE_URL"):
            load_config(tmp_path, environ={})

    def test_ai_request_settings(self, tmp_path: Path):
        cfg = load_config(tmp_path, environ={})
        assert (cfg.ai.temperature, cfg.ai.max_tokens) == (0.0, 4096)
        cfg = load_config(tmp_path, overrides={"ai": {"temperature": 0.2, "max_tokens": 8000}}, environ={})
        assert (cfg.ai.temperature, cfg.ai.max_tokens) == (0.2, 8000)
        for bad in ({"temperature": 3}, {"temperature": -0.1}, {"max_tokens": 0}):
            with pytest.raises(ConfigError):
                load_config(tmp_path, overrides={"ai": bad}, environ={})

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
        (tmp_path / ".env").write_bytes("﻿AI_1_API_KEY=sk-groq-123456789012\nAI_1_MODEL=g\n".encode("utf-8"))
        (ep,) = load_config(tmp_path, environ={}).ai_endpoints
        assert ep.api_key == "sk-groq-123456789012" and ep.model == "g"

    @pytest.mark.parametrize(
        ("line", "expected"),
        [
            ("AI_1_MODEL=llama-x # free tier", "llama-x"),
            ("AI_1_MODEL=llama-x\t# tab before comment", "llama-x"),
            ('AI_1_MODEL="llama-x" # quoted, then a comment', "llama-x"),
            ("AI_1_MODEL='llama # x'", "llama # x"),  # a # inside quotes belongs to the value
            ("AI_1_MODEL=llama#x", "llama#x"),  # no whitespace before #: not a comment
            ('AI_1_MODEL="llama-x"', "llama-x"),
            ("AI_1_MODEL=llama-x", "llama-x"),
        ],
    )
    def test_inline_comments_and_quotes(self, tmp_path: Path, line: str, expected: str):
        (tmp_path / ".env").write_text(line + "\n", encoding="utf-8")
        assert load_config(tmp_path, environ={}).ai_endpoints[0].model == expected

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
