import json

import pytest
from scientific_reasoning.clients.config import (
    LLMConfigurationError,
    OpenAICompatibleSettings,
)


def valid_env() -> dict[str, str]:
    return {
        "LLM_MC_LLM_BASE_URL": "https://llm.example.test/v1",
        "LLM_MC_LLM_API_KEY": "secret-value-that-must-not-leak",
        "LLM_MC_LLM_LOW_COST_MODEL": "economy-model",
        "LLM_MC_LLM_STRONG_MODEL": "reasoning-model",
        "LLM_MC_LLM_REVIEWER_MODEL": "review-model",
        "LLM_MC_LLM_TIMEOUT_SECONDS": "45.5",
        "LLM_MC_LLM_MAX_RETRIES": "3",
        "LLM_MC_LLM_SUPPORTS_JSON_SCHEMA": "true",
        "LLM_MC_LLM_PRICING_FILE": "config/model-pricing.json",
    }


def test_settings_are_loaded_from_scoped_environment_mapping() -> None:
    settings = OpenAICompatibleSettings.from_env(valid_env())

    assert settings.base_url == "https://llm.example.test/v1"
    assert settings.api_key.get_secret_value() == "secret-value-that-must-not-leak"
    assert settings.low_cost_model == "economy-model"
    assert settings.strong_model == "reasoning-model"
    assert settings.reviewer_model == "review-model"
    assert settings.timeout_seconds == 45.5
    assert settings.max_retries == 3
    assert settings.capabilities.supports_json_schema is True
    assert settings.pricing_file.as_posix() == "config/model-pricing.json"


@pytest.mark.parametrize(
    "missing",
    [
        "LLM_MC_LLM_BASE_URL",
        "LLM_MC_LLM_API_KEY",
        "LLM_MC_LLM_LOW_COST_MODEL",
        "LLM_MC_LLM_STRONG_MODEL",
        "LLM_MC_LLM_REVIEWER_MODEL",
    ],
)
def test_required_environment_values_report_the_missing_name(missing: str) -> None:
    environ = valid_env()
    environ.pop(missing)

    with pytest.raises(LLMConfigurationError, match=missing):
        OpenAICompatibleSettings.from_env(environ)


def test_api_key_is_redacted_from_all_standard_representations() -> None:
    settings = OpenAICompatibleSettings.from_env(valid_env())
    secret = "secret-value-that-must-not-leak"

    assert secret not in repr(settings)
    assert secret not in str(settings)
    assert secret not in settings.model_dump_json()
    assert secret not in json.dumps(settings.model_dump(mode="json"))


@pytest.mark.parametrize("base_url", ["file:///tmp/api", "ftp://example.test/v1", "example.test"])
def test_only_http_and_https_base_urls_are_allowed(base_url: str) -> None:
    environ = valid_env()
    environ["LLM_MC_LLM_BASE_URL"] = base_url

    with pytest.raises(LLMConfigurationError, match="base URL"):
        OpenAICompatibleSettings.from_env(environ)


@pytest.mark.parametrize("timeout", ["0", "-1", "not-a-number"])
def test_timeout_must_be_positive(timeout: str) -> None:
    environ = valid_env()
    environ["LLM_MC_LLM_TIMEOUT_SECONDS"] = timeout

    with pytest.raises(LLMConfigurationError, match="timeout"):
        OpenAICompatibleSettings.from_env(environ)


@pytest.mark.parametrize("retries", ["-1", "6", "not-an-integer"])
def test_retry_count_is_bounded(retries: str) -> None:
    environ = valid_env()
    environ["LLM_MC_LLM_MAX_RETRIES"] = retries

    with pytest.raises(LLMConfigurationError, match="retries"):
        OpenAICompatibleSettings.from_env(environ)


def test_optional_values_have_safe_defaults() -> None:
    environ = valid_env()
    for name in (
        "LLM_MC_LLM_TIMEOUT_SECONDS",
        "LLM_MC_LLM_MAX_RETRIES",
        "LLM_MC_LLM_SUPPORTS_JSON_SCHEMA",
        "LLM_MC_LLM_PRICING_FILE",
    ):
        environ.pop(name)

    settings = OpenAICompatibleSettings.from_env(environ)

    assert settings.timeout_seconds == 120.0
    assert settings.max_retries == 2
    assert settings.capabilities.supports_json_schema is False
    assert settings.pricing_file is None
