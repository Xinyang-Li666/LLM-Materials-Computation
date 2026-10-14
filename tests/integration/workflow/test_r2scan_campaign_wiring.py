from __future__ import annotations

import json
from pathlib import Path

from llm_materials.codex_bridge import CodexBridge, CodexRequest, IntentKind, UserIntent
from llm_materials.contracts.execution import ApprovalStage
from llm_materials.runtime import RuntimeSettings, build_runtime
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.artifacts import ResearchArtifactStore, ResearchArtifactType
from llm_materials.workflow.events import EventType, make_event


def _draft(backend, artifact, event_type: EventType) -> None:  # type: ignore[no-untyped-def]
    state = backend.workflow.status(artifact.project_id)
    backend.workflow.event_store.append(
        make_event(
            artifact.project_id,
            state.revision + 1,
            event_type,
            "planner",
            {
                "artifact_type": artifact.artifact_type.value,
                "artifact_version": artifact.version,
                "artifact_hash": artifact.content_hash,
            },
            previous_hash=state.last_event_hash,
        ),
        expected_revision=state.revision,
    )


def _ready_r2scan_runtime(tmp_path: Path):  # type: ignore[no-untyped-def]
    backend = build_runtime(RuntimeSettings(data_root=tmp_path))
    artifacts = ResearchArtifactStore(StorageLayout(tmp_path))
    project_id = "r2scan-candidate-v1"
    backend.workflow.create_project(project_id, "researcher")
    design = artifacts.write(
        project_id,
        ResearchArtifactType.DESIGN,
        1,
        {
            "campaign_kind": "r2scan_candidate_library",
            "objective": "prepare candidate geometries only",
        },
    )
    _draft(backend, design, EventType.DESIGN_DRAFTED)
    backend.workflow.approve_design(project_id, design.content_hash, "researcher")
    plan = artifacts.write(
        project_id,
        ResearchArtifactType.PLAN,
        1,
        {"steps": ["register functions", "prepare review package"]},
    )
    _draft(backend, plan, EventType.PLAN_DRAFTED)
    backend.workflow.approve_plan(project_id, plan.content_hash, "researcher")
    backend.workflow.authorize_start(
        project_id,
        "researcher",
        plan_version=plan.version,
        plan_hash=plan.content_hash,
    )
    return CodexBridge(backend), backend, artifacts, project_id


def _advance(bridge: CodexBridge, project_id: str) -> object:
    return bridge.handle(
        CodexRequest(
            request_id="r2scan-advance",
            intent=UserIntent(kind=IntentKind.RUN_UNTIL_PAUSE, project_id=project_id),
        )
    )


def test_run_until_pause_reports_campaign_gate_without_side_effects(tmp_path: Path) -> None:
    bridge, backend, artifacts, project_id = _ready_r2scan_runtime(tmp_path)
    revision = backend.workflow.status(project_id).revision

    first = _advance(bridge, project_id)
    repeated = _advance(bridge, project_id)

    assert first.ok and repeated.ok
    assert first.result == repeated.result
    assert first.result is not None
    assert first.result["phase"] == "ready"
    assert first.result["paused"] is True
    assert first.result["campaign_stage"] == "audit_complete"
    assert first.result["next_stage"] == "structure_capability_review"
    assert first.result["pause_code"] == "HUMAN_REVIEW_REQUIRED"
    assert first.result["missing_functions"] == []
    assert first.result["structure_capability_routes"] == {
        "mp_static": "llm_matgen.sources.mp.MPCollector",
        "gap20_carbon": "MatGenAdapter.review_trajectory",
        "solid_solution": "MatGenAdapter.generate:doping-chain",
        "reaction_64atom": "reference_frame+MatGenAdapter.generate:doping-chain",
        "bulk_seed_classification": "campaign_manifest_classification",
    }
    assert backend.workflow.status(project_id).revision == revision
    assert backend.workflow.current_approval(project_id, ApprovalStage.SUBMISSION) is None
    assert artifacts.next_version(project_id, ResearchArtifactType.CAMPAIGN_STATE) == 1


def test_non_r2scan_ready_project_keeps_existing_capability_error(tmp_path: Path) -> None:
    bridge, backend, artifacts, project_id = _ready_r2scan_runtime(tmp_path)
    replacement = artifacts.write(
        project_id,
        ResearchArtifactType.DESIGN,
        2,
        {"campaign_kind": "elastic", "objective": "elastic constants"},
    )
    _draft(backend, replacement, EventType.DESIGN_DRAFTED)
    backend.workflow.approve_design(
        project_id,
        replacement.content_hash,
        "researcher",
        artifact_version=2,
    )
    new_plan = artifacts.write(
        project_id,
        ResearchArtifactType.PLAN,
        2,
        {"steps": ["prepare elastic"]},
    )
    _draft(backend, new_plan, EventType.PLAN_DRAFTED)
    backend.workflow.approve_plan(
        project_id,
        new_plan.content_hash,
        "researcher",
        artifact_version=2,
    )
    backend.workflow.authorize_start(
        project_id,
        "researcher",
        plan_version=2,
        plan_hash=new_plan.content_hash,
    )

    response = _advance(bridge, project_id)

    assert response.ok is False
    assert response.error is not None
    assert response.error.code == "CAPABILITY_UNAVAILABLE"


def test_ready_campaign_reports_persisted_execution_status_without_reopening_review(
    tmp_path: Path,
) -> None:
    bridge, _backend, _artifacts, project_id = _ready_r2scan_runtime(tmp_path)
    project_dir = StorageLayout(tmp_path).project_dir(project_id)
    project_dir.mkdir(parents=True, exist_ok=True)
    (project_dir / "execution-status.json").write_text(
        json.dumps(
            {
                "phase": "executing",
                "total_count": 3,
                "active_count": 2,
                "unsubmitted_count": 1,
                "scheduler_success_count": 0,
                "scheduler_failure_count": 0,
                "needs_attention_count": 0,
                "output_complete_count": 0,
                "scientifically_accepted_count": 0,
                "refill_paused": False,
            }
        ),
        encoding="utf-8",
    )

    response = _advance(bridge, project_id)

    assert response.ok is True
    assert response.result is not None
    assert response.result["execution_status"]["active_count"] == 2
    assert response.result["scheduler_status"] == "in_progress"
    assert response.result["output_status"] == "not_complete"
    assert response.result["scientific_status"] == "not_accepted"
    assert response.result["next_safe_actions"] == ["continue scheduled monitoring"]
    assert response.result["pause_code"] == "EXECUTION_IN_PROGRESS"


def test_status_report_keeps_scheduler_output_and_science_separate(
    tmp_path: Path,
) -> None:
    bridge, _backend, _artifacts, project_id = _ready_r2scan_runtime(tmp_path)
    project_dir = StorageLayout(tmp_path).project_dir(project_id)
    project_dir.mkdir(parents=True, exist_ok=True)
    (project_dir / "execution-status.json").write_text(
        json.dumps(
            {
                "phase": "output_complete_awaiting_scientific_acceptance",
                "total_count": 2,
                "active_count": 0,
                "unsubmitted_count": 0,
                "scheduler_success_count": 2,
                "scheduler_failure_count": 0,
                "needs_attention_count": 0,
                "output_complete_count": 2,
                "scientifically_accepted_count": 0,
                "refill_paused": False,
            }
        ),
        encoding="utf-8",
    )

    response = _advance(bridge, project_id)

    assert response.ok
    assert response.result is not None
    assert response.result["scheduler_status"] == "completed"
    assert response.result["output_status"] == "complete"
    assert response.result["scientific_status"] == "awaiting_review"


def test_inconsistent_status_snapshot_cannot_claim_scientific_acceptance(
    tmp_path: Path,
) -> None:
    bridge, _backend, _artifacts, project_id = _ready_r2scan_runtime(tmp_path)
    project_dir = StorageLayout(tmp_path).project_dir(project_id)
    project_dir.mkdir(parents=True, exist_ok=True)
    (project_dir / "execution-status.json").write_text(
        json.dumps(
            {
                "phase": "scientifically_accepted",
                "total_count": 2,
                "active_count": 0,
                "unsubmitted_count": 0,
                "scheduler_success_count": 2,
                "scheduler_failure_count": 0,
                "needs_attention_count": 0,
                "output_complete_count": 2,
                "scientifically_accepted_count": 0,
                "refill_paused": False,
            }
        ),
        encoding="utf-8",
    )

    response = _advance(bridge, project_id)

    assert not response.ok
    assert response.result is None
