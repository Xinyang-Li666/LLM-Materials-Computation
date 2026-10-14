import json
from pathlib import Path

import pytest
from llm_materials.config.loader import ConfigLoadError, load_local_config


def _write(path: Path, payload: dict[str, object]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def test_discovery_precedence_prefers_explicit_then_environment_then_project(
    tmp_path: Path,
) -> None:
    project = tmp_path / "project"
    explicit = _write(tmp_path / "explicit.json", {"ssh": {"host": "explicit.example"}})
    from_env = _write(tmp_path / "env.json", {"ssh": {"host": "env.example"}})
    _write(project / ".local" / "config.json", {"ssh": {"host": "project.example"}})

    loaded = load_local_config(
        explicit,
        project_root=project,
        environ={"LLM_MC_CONFIG": str(from_env)},
    )

    assert loaded.source_path == explicit.resolve()
    assert loaded.config.ssh.host == "explicit.example"


def test_relative_paths_resolve_from_config_directory_and_input_is_not_mutated(
    tmp_path: Path,
) -> None:
    path = _write(
        tmp_path / ".local" / "config.json",
        {
            "knowledge": {
                "scicrucible_root": "knowledge/中文知识",
                "managed_root": "knowledge/managed",
                "sources_root": "knowledge/sources",
                "index_path": "knowledge/index.sqlite3",
            }
        },
    )
    environment = {"UNRELATED": "keep"}

    loaded = load_local_config(path, project_root=tmp_path, environ=environment)

    assert loaded.config.knowledge.scicrucible_root == (
        path.parent / "knowledge" / "中文知识"
    ).resolve()
    assert environment == {"UNRELATED": "keep"}


def test_environment_overrides_secrets_and_models_without_exposing_secret_in_hash(
    tmp_path: Path,
) -> None:
    path = _write(
        tmp_path / "config.json",
        {
            "llm": {
                "mode": "openai_compatible",
                "openai_compatible": {
                    "enabled": True,
                    "base_url": "https://old.example/v1",
                    "api_key": "old-secret",
                    "low_cost_model": "old-low",
                    "strong_model": "old-strong",
                    "reviewer_model": "old-review",
                },
            }
        },
    )
    first_env = {
        "LLM_MC_LLM_API_KEY": "first-secret",
        "LLM_MC_LLM_BASE_URL": "https://new.example/v1",
        "LLM_MC_LLM_LOW_COST_MODEL": "new-low",
        "LLM_MC_LLM_STRONG_MODEL": "new-strong",
        "LLM_MC_LLM_REVIEWER_MODEL": "new-review",
    }
    second_env = {**first_env, "LLM_MC_LLM_API_KEY": "second-secret"}

    first = load_local_config(path, project_root=tmp_path, environ=first_env)
    second = load_local_config(path, project_root=tmp_path, environ=second_env)

    service = first.config.llm.openai_compatible
    assert service.base_url == "https://new.example/v1"
    assert service.api_key is not None
    assert service.api_key.get_secret_value() == "first-secret"
    assert first.canonical_hash == second.canonical_hash
    assert "first-secret" not in first.model_dump_json()


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('{"schema_version":1,"schema_version":1}', "duplicate JSON key"),
        ("[]", "configuration root must be an object"),
        ('{"schema_version":2}', "schema_version"),
        ("{broken", "invalid JSON"),
    ],
)
def test_invalid_json_and_incompatible_schema_are_rejected(
    tmp_path: Path, text: str, message: str
) -> None:
    path = tmp_path / "config.json"
    path.write_text(text, encoding="utf-8")

    with pytest.raises(ConfigLoadError, match=message):
        load_local_config(path, project_root=tmp_path, environ={})


def test_missing_configuration_returns_actionable_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigLoadError, match="configuration file was not found"):
        load_local_config(None, project_root=tmp_path, environ={})
