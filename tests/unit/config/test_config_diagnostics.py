from __future__ import annotations

import json
from pathlib import Path

import pytest
from llm_materials.config.diagnostics import diagnose_local_config
from llm_materials.config.loader import ConfigLoadError, load_local_config


def _write_config(path: Path, *, canary: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "knowledge": {
                    "scicrucible_source": f"D:/private/{canary}",
                },
                "llm": {
                    "mode": "openai_compatible",
                    "openai_compatible": {
                        "enabled": True,
                        "base_url": "https://example.invalid/v1",
                        "api_key": canary,
                        "low_cost_model": "small",
                        "strong_model": "strong",
                        "reviewer_model": "reviewer",
                    },
                },
                "external_services": {
                    "materials_project": {"api_key": canary},
                },
                "ssh": {"private_key_path": f"D:/private/{canary}.key"},
            }
        ),
        encoding="utf-8",
    )


def test_diagnostic_report_never_contains_sensitive_values(tmp_path: Path) -> None:
    canary = "TOP-SECRET-CANARY-9147"
    config_path = tmp_path / "config.json"
    _write_config(config_path, canary=canary)
    loaded = load_local_config(config_path, project_root=tmp_path, environ={})

    report = diagnose_local_config(loaded)
    rendered = report.model_dump_json()

    assert canary not in rendered
    assert canary not in repr(report)
    assert report.secrets_configured == {
        "llm_api_key": True,
        "materials_project_api_key": True,
        "ssh_private_key": True,
    }
    assert report.llm_status == "configured"


def test_validation_error_does_not_echo_secret(tmp_path: Path) -> None:
    canary = "INVALID-SECRET-CANARY-4412"
    config_path = tmp_path / "config.json"
    _write_config(config_path, canary=canary)
    payload = json.loads(config_path.read_text(encoding="utf-8"))
    payload["llm"]["openai_compatible"]["base_url"] = []
    config_path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ConfigLoadError) as caught:
        load_local_config(config_path, project_root=tmp_path, environ={})

    assert canary not in str(caught.value)
