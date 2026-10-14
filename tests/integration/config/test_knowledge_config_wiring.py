from __future__ import annotations

import json
from pathlib import Path

from llm_materials.config.bootstrap import initialize_local_workspace
from llm_materials.config.knowledge import build_local_knowledge_backend
from llm_materials.config.loader import load_local_config


def test_loaded_config_builds_one_private_knowledge_backend(tmp_path: Path) -> None:
    initialized = initialize_local_workspace(tmp_path)
    payload = json.loads(initialized.config_path.read_text(encoding="utf-8"))
    payload["knowledge"]["scicrucible_source"] = "knowledge/external-copy"
    initialized.config_path.write_text(json.dumps(payload), encoding="utf-8")
    loaded = load_local_config(None, project_root=tmp_path, environ={})

    backend = build_local_knowledge_backend(loaded)

    assert backend.roots == (
        loaded.config.knowledge.scicrucible_root,
        loaded.config.knowledge.managed_root,
    )
    assert backend.index_path == loaded.config.knowledge.index_path
