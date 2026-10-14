"""Real Codex bridge -> MatGen service -> structure artifacts smoke test."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from llm_materials.codex_bridge import (
    ApprovalIntent,
    CodexBridge,
    CodexRequest,
    IntentKind,
    UserIntent,
)
from llm_materials.config.bootstrap import initialize_local_workspace
from llm_materials.contracts.execution import ApprovalStage
from llm_materials.matgen.operation_models import StructureOperationRequest
from llm_materials.runtime import RuntimeSettings, build_runtime
from llm_materials.workflow.approval import content_hash
from llm_materials.workflow.artifacts import ResearchArtifactType
from pymatgen.core import Lattice, Molecule, Structure


def _call(bridge: CodexBridge, kind: IntentKind, project: str, **kwargs: object):
    response = bridge.handle(
        CodexRequest(
            request_id=f"{kind.value}-{project}",
            intent=UserIntent(kind=kind, project_id=project, **kwargs),
        )
    )
    assert response.ok, response.error
    assert response.result is not None
    return response.result


def _setup(
    tmp_path: Path,
    *,
    scope_in_plan: bool,
    source_kind: str = "local",
    invalid_target: bool = False,
):
    config_root = tmp_path / "config"
    initialized = initialize_local_workspace(config_root)
    if source_kind == "mp":
        config = json.loads(initialized.config_path.read_text(encoding="utf-8"))
        config["external_services"]["materials_project"]["api_key"] = "test-only-mp-key"
        initialized.config_path.write_text(json.dumps(config), encoding="utf-8")
    backend = build_runtime(
        RuntimeSettings(
            data_root=tmp_path / "state",
            project_root=config_root,
        )
    )
    bridge = CodexBridge(backend)
    project = "cu-vacancy"
    _call(bridge, IntentKind.CREATE, project, actor="researcher")
    root = tmp_path / "state" / "projects" / project
    source = root / "sources" / "cu.vasp"
    source.parent.mkdir(parents=True)
    Structure(
        Lattice.cubic(3.6),
        ["Cu"] * 4,
        [[0, 0, 0], [0, 0.5, 0.5], [0.5, 0, 0.5], [0.5, 0.5, 0]],
    ).to(fmt="poscar", filename=str(source))
    raw_request = {
        "operation_id": "cu-vacancy-1",
        "steps": [
            {
                "step_id": "generate",
                "kind": "generate",
                "request": {
                    "request_id": "vacancy-1",
                    "generator": "vacancy",
                    "input_refs": ["sources/cu.vasp"],
                    "parameters": {
                        "target_elements": ["Al" if invalid_target else "Cu"],
                        "counts": [1],
                        "variants_per_count": 1,
                    },
                    "formats": ["poscar"],
                    "seed": 17,
                    "max_structures": 1,
                    "max_atoms": 100,
                    "viewer": False,
                },
            },
            {"step_id": "check", "kind": "check"},
            {
                "step_id": "export",
                "kind": "export",
                "formats": ["lammps-data"],
                "lammps_type_map": {"1": "Al", "2": "Cu"},
            },
        ],
        "required_elements": ["Cu"],
        "max_total_structures": 1,
    }
    if source_kind in {"import", "mp"}:
        source_step = (
            {"step_id": "source", "kind": "import", "source_refs": ["sources/cu.vasp"]}
            if source_kind == "import"
            else {"step_id": "source", "kind": "collect_mp", "material_ids": ["mp-1"]}
        )
        raw_request["steps"].insert(0, source_step)
        raw_request["steps"][1]["request"]["input_refs"] = ["@step:source:0"]
    request = StructureOperationRequest.model_validate(raw_request)
    store = backend.workflow.artifacts
    design = store.write(project, ResearchArtifactType.DESIGN, 1, {"objective": "Cu vacancy"})
    backend.workflow.approve_design(project, design.content_hash, "researcher")
    plan_content = {"steps": ["generate Cu vacancy"], "approval_gates": ["start"]}
    if scope_in_plan:
        plan_content["structure_operations"] = [
            {
                "operation_id": request.operation_id,
                "request_hash": content_hash(request.model_dump(mode="json")),
            }
        ]
    plan = store.write(project, ResearchArtifactType.PLAN, 1, plan_content)
    backend.workflow.approve_plan(project, plan.content_hash, "researcher")
    backend.workflow.authorize_start(project, "researcher")
    return bridge, project, raw_request


def test_codex_structure_operation_uses_real_matgen_and_reuses_result(tmp_path: Path) -> None:
    bridge, project, request = _setup(tmp_path, scope_in_plan=True)
    capabilities = _call(
        bridge, IntentKind.MATGEN_CAPABILITIES, project, payload={"generator": "vacancy"}
    )
    assert capabilities["orchestration_supported"] is True
    prepared = _call(
        bridge, IntentKind.PREPARE_STRUCTURES, project, payload={"structure_operation": request}
    )
    assert prepared["authorized_by_existing_plan"] is True
    payload = {
        "manifest_version": prepared["manifest_version"],
        "manifest_hash": prepared["manifest_hash"],
    }
    first = _call(bridge, IntentKind.EXECUTE_STRUCTURES, project, payload=payload)
    assert first["state"] == "completed", first["errors"]
    assert len(first["outputs"]) == 1
    assert first["outputs"][0]["atom_count"] == 3
    assert first["exports"][0]["metadata"]["type_map"] == {"1": "Al", "2": "Cu"}
    assert first["exports"][0]["ref"].startswith("structures/cu-vacancy-1/export/")
    assert first == _call(bridge, IntentKind.EXECUTE_STRUCTURES, project, payload=payload)
    status = _call(bridge, IntentKind.STATUS, project)
    assert status["structure_operations"][0]["state"] == "completed"


def test_out_of_plan_structure_operation_requires_exact_action_approval(tmp_path: Path) -> None:
    bridge, project, request = _setup(tmp_path, scope_in_plan=False)
    prepared = _call(
        bridge, IntentKind.PREPARE_STRUCTURES, project, payload={"structure_operation": request}
    )
    assert prepared["state"] == "needs_action_approval"
    payload = {
        "manifest_version": prepared["manifest_version"],
        "manifest_hash": prepared["manifest_hash"],
    }
    blocked = bridge.handle(
        CodexRequest(
            request_id="blocked",
            intent=UserIntent(
                kind=IntentKind.EXECUTE_STRUCTURES,
                project_id=project,
                payload=payload,
            ),
        )
    )
    assert blocked.ok is False
    _call(
        bridge,
        IntentKind.APPROVE,
        project,
        approval=ApprovalIntent(
            stage=ApprovalStage.ACTION,
            artifact_version=prepared["manifest_version"],
            artifact_hash=prepared["manifest_hash"],
            actor="researcher",
        ),
    )
    result = _call(bridge, IntentKind.EXECUTE_STRUCTURES, project, payload=payload)
    assert result["state"] == "completed", result["errors"]


@pytest.mark.parametrize("source_kind", ["import", "mp"])
def test_source_steps_feed_actual_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source_kind: str
) -> None:
    if source_kind == "mp":
        from llm_matgen.sources.mp import MPCollector

        def fake_download(self, material_ids, output_dir):
            assert material_ids == ["mp-1"]
            assert self._api_key == "test-only-mp-key"
            output_dir.mkdir(parents=True)
            path = output_dir / "mp-1.vasp"
            Structure(
                Lattice.cubic(3.6),
                ["Cu"] * 4,
                [[0, 0, 0], [0, 0.5, 0.5], [0.5, 0, 0.5], [0.5, 0.5, 0]],
            ).to(fmt="poscar", filename=str(path))
            return SimpleNamespace(successes=[SimpleNamespace(local_path=path)], failures=[])

        monkeypatch.setattr(MPCollector, "download", fake_download)
    bridge, project, request = _setup(tmp_path, scope_in_plan=True, source_kind=source_kind)
    prepared = _call(
        bridge, IntentKind.PREPARE_STRUCTURES, project, payload={"structure_operation": request}
    )
    result = _call(
        bridge,
        IntentKind.EXECUTE_STRUCTURES,
        project,
        payload={
            "manifest_version": prepared["manifest_version"],
            "manifest_hash": prepared["manifest_hash"],
        },
    )
    assert result["state"] == "completed", result["errors"]
    assert len(result["sources"]["source"]) == 1


def test_plain_continue_executes_the_same_frozen_operation(tmp_path: Path) -> None:
    bridge, project, request = _setup(tmp_path, scope_in_plan=True)
    _call(bridge, IntentKind.PREPARE_STRUCTURES, project, payload={"structure_operation": request})
    result = _call(bridge, IntentKind.RUN_UNTIL_PAUSE, project, message="继续")
    assert result["structure_operation"]["state"] == "completed"


def test_failed_generation_is_not_reported_as_success_or_retried(tmp_path: Path) -> None:
    bridge, project, request = _setup(tmp_path, scope_in_plan=True, invalid_target=True)
    prepared = _call(
        bridge, IntentKind.PREPARE_STRUCTURES, project, payload={"structure_operation": request}
    )
    payload = {
        "manifest_version": prepared["manifest_version"],
        "manifest_hash": prepared["manifest_hash"],
    }
    first = _call(bridge, IntentKind.EXECUTE_STRUCTURES, project, payload=payload)
    assert first["state"] == "failed"
    assert first["outputs"] == []
    assert first["errors"]
    assert first == _call(bridge, IntentKind.EXECUTE_STRUCTURES, project, payload=payload)


def test_changed_source_is_rejected_before_first_execution(tmp_path: Path) -> None:
    bridge, project, request = _setup(tmp_path, scope_in_plan=True)
    prepared = _call(
        bridge, IntentKind.PREPARE_STRUCTURES, project, payload={"structure_operation": request}
    )
    source = tmp_path / "state" / "projects" / project / "sources" / "cu.vasp"
    source.write_text(source.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    response = bridge.handle(
        CodexRequest(
            request_id="changed-source",
            intent=UserIntent(
                kind=IntentKind.EXECUTE_STRUCTURES,
                project_id=project,
                payload={
                    "manifest_version": prepared["manifest_version"],
                    "manifest_hash": prepared["manifest_hash"],
                },
            ),
        )
    )
    assert response.ok is False
    assert "changed after preparation" in response.error.message


def test_interrupted_generation_never_relaunches_automatically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_materials.matgen.adapter import MatGenAdapter

    bridge, project, request = _setup(tmp_path, scope_in_plan=True)
    prepared = _call(
        bridge, IntentKind.PREPARE_STRUCTURES, project, payload={"structure_operation": request}
    )
    payload = {
        "manifest_version": prepared["manifest_version"],
        "manifest_hash": prepared["manifest_hash"],
    }
    calls = 0

    def interrupted(self, *args, **kwargs):
        nonlocal calls
        calls += 1
        raise RuntimeError("uncertain component interruption")

    monkeypatch.setattr(MatGenAdapter, "generate_detailed", interrupted)
    first = bridge.handle(
        CodexRequest(
            request_id="interrupted",
            intent=UserIntent(
                kind=IntentKind.EXECUTE_STRUCTURES, project_id=project, payload=payload
            ),
        )
    )
    assert first.ok is False
    second = _call(bridge, IntentKind.EXECUTE_STRUCTURES, project, payload=payload)
    assert second["state"] == "needs_reconciliation"
    assert calls == 1


def test_surface_to_adsorption_requires_and_records_selected_candidate(tmp_path: Path) -> None:
    bridge, project, _ = _setup(tmp_path, scope_in_plan=False)
    molecule = tmp_path / "state" / "projects" / project / "sources" / "o.xyz"
    Molecule(["O"], [[0, 0, 0]]).to(fmt="xyz", filename=str(molecule))
    request = {
        "operation_id": "cu-surface-o",
        "steps": [
            {
                "step_id": "surface",
                "kind": "generate",
                "request": {
                    "request_id": "surface-1",
                    "generator": "surface",
                    "input_refs": ["sources/cu.vasp"],
                    "parameters": {
                        "miller_indices": [[1, 0, 0]],
                        "min_slab_size": 6,
                        "min_vacuum_size": 10,
                    },
                    "formats": ["poscar"],
                    "seed": 0,
                    "max_structures": 4,
                    "max_atoms": 100,
                    "viewer": False,
                },
            },
            {
                "step_id": "adsorb",
                "kind": "generate",
                "surface_source_step": "surface",
                "surface_candidate_index": 0,
                "request": {
                    "request_id": "adsorb-1",
                    "generator": "adsorption",
                    "input_refs": ["@step:surface:0", "sources/o.xyz"],
                    "parameters": {
                        "anchor_index": 1,
                        "site_kinds": ["ontop"],
                        "site_height": 2.0,
                        "max_structures": 1,
                    },
                    "formats": ["poscar"],
                    "seed": 0,
                    "max_structures": 1,
                    "max_atoms": 100,
                    "viewer": False,
                },
            },
        ],
        "required_elements": ["Cu", "O"],
        "max_total_structures": 5,
    }
    prepared = _call(
        bridge, IntentKind.PREPARE_STRUCTURES, project, payload={"structure_operation": request}
    )
    assert prepared["state"] == "needs_action_approval"
    _call(
        bridge,
        IntentKind.APPROVE,
        project,
        approval=ApprovalIntent(
            stage=ApprovalStage.ACTION,
            artifact_version=prepared["manifest_version"],
            artifact_hash=prepared["manifest_hash"],
            actor="researcher",
        ),
    )
    result = _call(
        bridge,
        IntentKind.EXECUTE_STRUCTURES,
        project,
        payload={
            "manifest_version": prepared["manifest_version"],
            "manifest_hash": prepared["manifest_hash"],
        },
    )
    assert result["state"] == "completed", result["errors"]
    assert result["sources"]["surface"]
    assert len(result["outputs"]) == 1
    assert result["checks"][0]["surface_selection"]["actor"] == "researcher"
