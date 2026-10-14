from __future__ import annotations

import pytest
from llm_materials.workflow.ports import StepStatus, WorkflowStepRequest
from llm_materials.workflow.transport_steps import TransportPreparationSteps


def request():
    from tests.unit.recipes.test_transport import parameters
    from tests.unit.recipes.test_transport_render import binding

    return WorkflowStepRequest(
        project_id="gk",
        action_id="prepare",
        inputs={
            "parameters": parameters().model_dump(mode="json"),
            "binding": binding().model_dump(mode="json"),
            "run_id": "gk1",
            "stage": "npt_equilibration",
            "structure_path": "structure.data",
            "profile_id": "local",
            "profile_hash": "a" * 64,
            "approval_hash": "b" * 64,
            "source_hashes": {"structure.data": "c" * 64, "model.pb": "f" * 64},
        },
    )


def test_prepare_is_deterministic_and_does_not_submit():
    adapter = TransportPreparationSteps()
    first, second = adapter.prepare(request()), adapter.prepare(request())
    assert first == second
    assert first.status is StepStatus.COMPLETED
    assert first.payload["submitted_count"] == 0
    assert len(first.payload["execution_tasks"]) == 1
    assert len(first.payload["recipe_cards"]) == 2


def test_task_input_hash_matches_existing_dispatcher_byte_hash(tmp_path):
    import hashlib
    from llm_materials.execution.dispatcher import execution_input_hash

    raw=request().model_dump(mode="json")
    model=b"model fixture"
    structure=b"structure fixture"
    digest=hashlib.sha256(model).hexdigest()
    raw["inputs"]["binding"]["model_hash"]=digest
    raw["inputs"]["source_hashes"]={"model.pb":digest,
                                      "structure.data":hashlib.sha256(structure).hexdigest()}
    result=TransportPreparationSteps().prepare(WorkflowStepRequest(**raw))
    task=result.payload["execution_tasks"][0]
    folder=tmp_path/task["task_id"]
    folder.mkdir()
    for name,text in result.payload["task_files"][task["task_id"]].items():
        (folder/name).write_bytes(text.encode("utf-8"))
    (folder/"model.pb").write_bytes(model)
    (folder/"structure.data").write_bytes(structure)
    assert execution_input_hash(folder,task["forward_files"])==task["input_hash"]


def test_production_without_drift_receipts_is_refused():
    raw = request().model_dump(mode="json")
    raw["inputs"]["stage"] = "production"
    with pytest.raises(ValueError, match="cell"):
        TransportPreparationSteps().prepare(WorkflowStepRequest(**raw))


def test_runtime_routes_transport_design_and_requests_prepared_snapshot(tmp_path):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from llm_materials.runtime import _RuntimeOperations
    from llm_materials.workflow.orchestration import CapabilityUnavailable

    approval = SimpleNamespace(artifact_version=1, artifact_hash="a" * 64)
    workflow = Mock()
    workflow.current_approval.return_value = approval
    artifacts = Mock()
    artifacts.read.return_value = SimpleNamespace(
        content_hash="a" * 64, content={"campaign_kind": "green_kubo_transport"}
    )
    layout = Mock()
    layout.project_dir.return_value = tmp_path
    ops = _RuntimeOperations(workflow, artifacts, Mock(), Mock(), layout, Mock())
    with pytest.raises(CapabilityUnavailable, match="TRANSPORT_PREPARATION"):
        ops._prepare_transport_stage("gk")


def test_frozen_stage_reuses_manifest_and_preserves_submission_gate(tmp_path):
    import json
    from types import SimpleNamespace
    from unittest.mock import Mock

    from llm_materials.storage.layout import StorageLayout
    from llm_materials.workflow.approval import content_hash
    from llm_materials.workflow.artifacts import ResearchArtifactStore, ResearchArtifactType
    from llm_materials.workflow.states import WorkflowPhase
    from llm_materials.workflow.transport_steps import freeze_prepared_transport_stage

    req = request()
    layout = StorageLayout(root=tmp_path)
    artifacts = ResearchArtifactStore(layout)
    plan = artifacts.write_next(
        "gk",
        ResearchArtifactType.PLAN,
        {
            "transport_parameters_hash": content_hash(req.inputs["parameters"]),
            "transport_binding_hash": content_hash(req.inputs["binding"]),
            "transport_profile_hash": req.inputs["profile_hash"],
        },
    )
    tasks = TransportPreparationSteps().prepare(req).payload["execution_tasks"]
    attempts = [
        {"task_id": t["task_id"], "input_hash": t["input_hash"], "attempt_id": "attempt-1"}
        for t in tasks
    ]
    directory = layout.project_dir("gk")
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "transport-preparation.json").write_text(
        json.dumps({"request": req.model_dump(mode="json"), "attempts": attempts}), encoding="utf-8"
    )
    workflow = Mock()
    workflow.current_approval.return_value = SimpleNamespace(
        artifact_version=plan.version, artifact_hash=plan.content_hash
    )
    workflow.status.return_value = SimpleNamespace(
        revision=1, last_event_hash="a" * 64, phase=WorkflowPhase.READY
    )
    first = freeze_prepared_transport_stage(workflow, artifacts, layout, "gk")
    second = freeze_prepared_transport_stage(workflow, artifacts, layout, "gk")
    assert first["manifest_hash"] == second["manifest_hash"]
    assert first["manifest_version"] == second["manifest_version"]
    assert first["submitted_count"] == 0
