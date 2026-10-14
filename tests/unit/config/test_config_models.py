from pathlib import Path
import json

import pytest
from llm_materials.config.models import (
    LlmMode,
    LocalConfig,
    ReasoningEffort,
    ResearchCollaborationMode,
    resolve_collaboration_mode,
)
from pydantic import ValidationError


def test_minimal_codex_config_uses_approved_model_policy() -> None:
    config = LocalConfig()

    assert config.schema_version == 1
    assert config.llm.mode is LlmMode.CODEX
    assert config.llm.codex.root.model == "gpt-5.6-sol"
    assert config.llm.codex.root.reasoning_effort is ReasoningEffort.MEDIUM
    assert config.llm.codex.model_policy["routine"].model == "gpt-5.6-luna"
    assert config.llm.codex.model_policy["critical"].model == "gpt-6-astra"
    assert config.llm.codex.max_parallel_workers == 3
    assert config.research.collaboration_mode is ResearchCollaborationMode.COLLABORATIVE


@pytest.mark.parametrize("mode", list(ResearchCollaborationMode))
def test_research_collaboration_mode_round_trips(mode: ResearchCollaborationMode) -> None:
    config = LocalConfig.model_validate({"research": {"collaboration_mode": mode.value}})

    assert config.research.collaboration_mode is mode


def test_unknown_research_collaboration_mode_is_rejected() -> None:
    with pytest.raises(ValidationError):
        LocalConfig.model_validate({"research": {"collaboration_mode": "hands_off"}})


def test_local_config_schema_snapshot_includes_research_mode() -> None:
    schema_path = Path(__file__).parents[3] / "schemas/config/local-config-v1.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))

    assert schema == LocalConfig.model_json_schema()


def test_explicit_mode_precedes_project_mode_and_configured_default() -> None:
    assert resolve_collaboration_mode(
        ResearchCollaborationMode.COLLABORATIVE,
        ResearchCollaborationMode.AUTONOMOUS,
        ResearchCollaborationMode.CO_RESEARCH,
    ) is ResearchCollaborationMode.CO_RESEARCH
    assert resolve_collaboration_mode(
        ResearchCollaborationMode.COLLABORATIVE,
        ResearchCollaborationMode.AUTONOMOUS,
    ) is ResearchCollaborationMode.AUTONOMOUS
    assert resolve_collaboration_mode(
        ResearchCollaborationMode.COLLABORATIVE
    ) is ResearchCollaborationMode.COLLABORATIVE


def test_complete_local_config_accepts_secret_values_without_exposing_repr() -> None:
    config = LocalConfig.model_validate(
        {
            "knowledge": {"scicrucible_source": "D:/research/SciCrucible/wiki"},
            "components": {
                "llm_matgen": {"mode": "external", "root": "D:/research/LLM-MatGen"}
            },
            "llm": {
                "mode": "openai_compatible",
                "openai_compatible": {
                    "enabled": True,
                    "base_url": "https://models.example/v1",
                    "api_key": "secret-canary",
                    "low_cost_model": "small",
                    "strong_model": "strong",
                    "reviewer_model": "reviewer",
                },
            },
            "external_services": {"materials_project": {"api_key": "mp-canary"}},
            "ssh": {
                "host": "cluster.example",
                "port": 65091,
                "username": "researcher",
                "private_key_path": "C:/keys/id_rsa",
            },
        }
    )

    assert config.knowledge.scicrucible_source == Path("D:/research/SciCrucible/wiki")
    assert config.llm.openai_compatible.api_key is not None
    assert "secret-canary" not in repr(config)
    assert "mp-canary" not in repr(config)


@pytest.mark.parametrize(
    "payload",
    [
        {"unknown": True},
        {"schema_version": 2},
        {"llm": {"mode": "unsupported"}},
        {"llm": {"codex": {"max_parallel_workers": 4}}},
        {"llm": {"codex": {"root": {"model": "x", "reasoning_effort": "ultra"}}}},
        {"ssh": {"port": -1}},
        {"knowledge": {"sources_root": ""}},
    ],
)
def test_invalid_configuration_is_rejected(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        LocalConfig.model_validate(payload)


def test_enabled_openai_compatible_mode_requires_complete_service_configuration() -> None:
    with pytest.raises(ValidationError, match="requires base_url, api_key and all model names"):
        LocalConfig.model_validate(
            {"llm": {"mode": "openai_compatible", "openai_compatible": {"enabled": True}}}
        )


def test_default_knowledge_source_is_portable():
    from llm_materials.config.models import KnowledgeConfig
    assert KnowledgeConfig().scicrucible_source == Path("knowledge/sources")
