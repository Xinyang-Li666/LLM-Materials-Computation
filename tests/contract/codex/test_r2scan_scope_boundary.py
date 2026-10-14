from __future__ import annotations

import ast
from pathlib import Path

from llm_materials.campaigns.r2scan.models import R2ScanStage
from llm_materials.codex_bridge import IntentKind

ROOT = Path(__file__).parents[3]
CAMPAIGN_ROOT = (
    ROOT
    / "packages"
    / "llm_materials"
    / "src"
    / "llm_materials"
    / "campaigns"
    / "r2scan"
)


def test_r2scan_adapter_contains_only_the_approved_thin_modules() -> None:
    modules = {path.name for path in CAMPAIGN_ROOT.glob("*.py")}

    assert modules == {
        "__init__.py",
        "models.py",
        "registry.py",
        "coordinator.py",
        "preparation.py",
    }
    assert not any(
        token in name
        for name in modules
        for token in ("dft", "label", "train", "active_learning", "ssh", "dispatcher")
    )


def test_r2scan_adapter_does_not_import_transport_or_scientific_engines() -> None:
    forbidden_roots = {"dpdispatcher", "paramiko", "ase", "pymatgen", "deepmd", "lammps"}
    imported_roots: set[str] = set()
    for path in CAMPAIGN_ROOT.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_roots.update(alias.name.split(".", maxsplit=1)[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_roots.add(node.module.split(".", maxsplit=1)[0])

    assert imported_roots.isdisjoint(forbidden_roots)


def test_current_campaign_has_no_dft_label_training_or_active_learning_stage() -> None:
    stages = {stage.value for stage in R2ScanStage}

    assert not any(
        token in stage
        for stage in stages
        for token in ("dft", "r2scan_label", "training", "active_learning")
    )


def test_existing_agent_intents_are_reused_without_a_second_cli() -> None:
    assert {intent.value for intent in IntentKind} == {
        "create",
        "discuss",
        "status",
        "approve",
        "add_web_evidence",
        "resume",
        "run_until_pause",
    }

