from __future__ import annotations

import json
from pathlib import Path

from llm_materials.cli import main
from llm_materials.config.bootstrap import initialize_local_workspace
from llm_materials.config.loader import load_local_config


def test_bootstrap_creates_private_template_and_workspace(tmp_path: Path) -> None:
    result = initialize_local_workspace(tmp_path)

    assert result.created is True
    assert result.config_path == tmp_path / ".local" / "config.json"
    payload = json.loads(result.config_path.read_text(encoding="utf-8"))
    assert payload["knowledge"]["scicrucible_root"] == "knowledge/scicrucible"
    assert payload["research"]["collaboration_mode"] == "collaborative"
    loaded = load_local_config(None, project_root=tmp_path, environ={})
    assert (
        loaded.config.knowledge.scicrucible_root
        == (tmp_path / ".local" / "knowledge" / "scicrucible").resolve()
    )
    expected = {
        ".local/knowledge/scicrucible",
        ".local/knowledge/sources",
        ".local/knowledge/managed/pages",
        ".local/knowledge/managed/revisions",
        ".local/knowledge/managed/metadata",
        ".local/knowledge/managed/method-cards",
        ".local/knowledge/managed/chunks",
        ".local/knowledge/index",
        ".local/cache",
    }
    assert all((tmp_path / relative).is_dir() for relative in expected)


def test_bootstrap_never_overwrites_existing_file(tmp_path: Path) -> None:
    first = initialize_local_workspace(tmp_path)
    before = first.config_path.read_bytes()
    before_mtime = first.config_path.stat().st_mtime_ns

    second = initialize_local_workspace(tmp_path)

    assert second.created is False
    assert second.config_path.read_bytes() == before
    assert second.config_path.stat().st_mtime_ns == before_mtime

    first.config_path.write_text("{broken", encoding="utf-8")
    third = initialize_local_workspace(tmp_path)
    assert third.created is False
    assert third.config_path.read_text(encoding="utf-8") == "{broken"


def test_permission_failure_is_only_a_safe_warning(tmp_path: Path, monkeypatch) -> None:
    def fail_permission(_path: Path) -> None:
        raise OSError("secret-canary-must-not-appear")

    monkeypatch.setattr(
        "llm_materials.config.bootstrap._restrict_config_permissions",
        fail_permission,
    )
    result = initialize_local_workspace(tmp_path)

    assert result.created is True
    assert result.warnings == ("CONFIG_PERMISSION_HARDENING_FAILED",)
    assert "secret-canary" not in repr(result)


def test_config_init_cli_outputs_redacted_json(tmp_path: Path, capsys) -> None:
    exit_code = main(["--project-root", str(tmp_path), "config", "init"])

    assert exit_code == 0
    output = json.loads(capsys.readouterr().out)
    assert output == {"created": True, "warning_codes": []}
