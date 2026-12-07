"""AI endpoints from numbered .env slots: parsing, ordering and fail-fast validation."""

import pytest

from parsextract.core.ai_endpoints import (
    AIEndpoint, legacy_ai_variables, parse_ai_endpoints, validate_ai_endpoints,
)
from parsextract.core.exceptions import ConfigError

KEY = "sk-test-key-0123456789abcdef"


def slot(n, url="https://api.example.com/v1", key=KEY, model="m", **extra):
    env = {f"AI_{n}_BASE_URL": url, f"AI_{n}_API_KEY": key, f"AI_{n}_MODEL": model}
    env.update({f"AI_{n}_{k.upper()}": v for k, v in extra.items()})
    return {k: v for k, v in env.items() if v is not None}


class TestParsing:
    def test_no_variables_means_no_endpoints(self):
        assert parse_ai_endpoints({"PATH": "/bin", "AIRFLOW_HOME": "x"}) == []

    def test_slots_are_ordered_numerically_and_gaps_are_fine(self):
        env = {**slot(10, model="ten"), **slot(2, model="two"), **slot(1, model="one")}
        assert [(e.slot, e.model) for e in parse_ai_endpoints(env)] == [(1, "one"), (2, "two"), (10, "ten")]

    def test_defaults_and_optional_fields(self):
        ep = parse_ai_endpoints(slot(3))[0]
        assert (ep.name, ep.style, ep.base_url, ep.api_key, ep.model) == ("ai3", "openai", "https://api.example.com/v1", KEY, "m")
        ep = parse_ai_endpoints(slot(1, style="Gemini", name="my.label"))[0]
        assert ep.style == "gemini" and ep.name == "my.label"

    def test_model_name_is_taken_verbatim(self):
        ep = parse_ai_endpoints(slot(1, model="meta-llama/llama-4-scout:free"))[0]
        assert ep.model == "meta-llama/llama-4-scout:free"

    def test_empty_values_count_as_unset(self):
        assert parse_ai_endpoints({"AI_1_BASE_URL": "", "AI_1_MODEL": "  "}) == []

    def test_key_is_not_in_repr(self):
        assert KEY not in repr(parse_ai_endpoints(slot(1))[0])

    @pytest.mark.parametrize("name", ["AI_1_BASEURL", "AI_1_MODEL_NAME", "AI_2_APIKEY"])
    def test_misspelt_variable_is_an_error(self, name):
        with pytest.raises(ConfigError, match="unknown variable " + name):
            parse_ai_endpoints({name: "x"})

    def test_slot_zero_is_an_error(self):
        with pytest.raises(ConfigError, match="start at 1"):
            parse_ai_endpoints({"AI_0_MODEL": "x"})


class TestValidation:
    def test_complete_slots_pass(self):
        eps = parse_ai_endpoints({**slot(1), **slot(2, url="https://openrouter.ai/api/v1", style="openai")})
        validate_ai_endpoints(eps)

    def test_local_server_needs_no_key(self):
        eps = parse_ai_endpoints(slot(1, url="http://localhost:11434/v1", key=None, model="llava"))
        validate_ai_endpoints(eps)
        assert eps[0].is_local and eps[0].is_complete()

    @pytest.mark.parametrize(("drop", "var"), [("BASE_URL", "AI_1_BASE_URL"), ("MODEL", "AI_1_MODEL"), ("API_KEY", "AI_1_API_KEY")])
    def test_incomplete_slot_names_the_missing_variable(self, drop, var):
        env = slot(1)
        del env[f"AI_1_{drop}"]
        env["AI_1_NAME"] = "x"  # keeps the slot present even when everything else is dropped
        with pytest.raises(ConfigError, match=f"AI slot 1 is incomplete: .*{var}"):
            validate_ai_endpoints(parse_ai_endpoints(env))

    def test_unsafe_url_is_reported_with_its_variable(self):
        with pytest.raises(ConfigError, match="AI_2_BASE_URL: plain http"):
            validate_ai_endpoints(parse_ai_endpoints({**slot(1), **slot(2, url="http://api.example.com/v1")}))

    def test_unknown_style(self):
        with pytest.raises(ConfigError, match="AI_1_STYLE must be one of"):
            validate_ai_endpoints(parse_ai_endpoints(slot(1, style="soap")))

    def test_duplicate_and_invalid_names(self):
        with pytest.raises(ConfigError, match="used by more than one slot"):
            validate_ai_endpoints(parse_ai_endpoints({**slot(1, name="a"), **slot(2, name="a")}))
        with pytest.raises(ConfigError, match="AI_1_NAME may only contain"):
            validate_ai_endpoints(parse_ai_endpoints(slot(1, name="bad name!")))

    def test_old_variables_without_slots_get_a_migration_message(self):
        legacy = legacy_ai_variables({"GROQ_API_KEY": "k", "GROQ_MODEL": "m", "OPENAI_API_KEY": ""})
        assert legacy == ["GROQ_API_KEY", "GROQ_MODEL"]
        with pytest.raises(ConfigError, match="no longer read.*AI_1_BASE_URL"):
            validate_ai_endpoints([], legacy)

    def test_old_variables_are_ignored_once_slots_exist(self):
        validate_ai_endpoints(parse_ai_endpoints(slot(1)), ["GROQ_API_KEY"])

    def test_no_endpoints_and_no_legacy_is_not_an_error(self):
        validate_ai_endpoints([], [])

    def test_dataclass_defaults(self):
        assert not AIEndpoint(slot=1, name="ai1").is_complete()
