from __future__ import annotations

import json
from pathlib import Path

import pytest
from llm_materials.codex_bridge import CodexBridge, CodexRequest, IntentKind, UserIntent
from llm_materials.runtime import RuntimeSettings, build_runtime
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.approval import content_hash
from llm_materials.workflow.artifacts import ResearchArtifactStore, ResearchArtifactType
from llm_materials.workflow.elastic_campaign import ElasticReferenceQualification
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


@pytest.mark.parametrize("custom_limits", [False, True])
def test_ready_elastic_project_freezes_reference_manifest_without_submit(
    tmp_path: Path,
    custom_limits: bool,
) -> None:
    backend = build_runtime(RuntimeSettings(data_root=tmp_path))
    artifacts = ResearchArtifactStore(StorageLayout(tmp_path))
    project_id = "elastic-production"
    backend.workflow.create_project(project_id, "researcher")
    design = artifacts.write(
        project_id,
        ResearchArtifactType.DESIGN,
        1,
        {"campaign_kind": "elastic", "objective": "elastic constants"},
    )
    _draft(backend, design, EventType.DESIGN_DRAFTED)
    backend.workflow.approve_design(project_id, design.content_hash, "researcher")
    plan = artifacts.write(
        project_id, ResearchArtifactType.PLAN, 1, {"steps": ["prepare reference"]}
    )
    _draft(backend, plan, EventType.PLAN_DRAFTED)
    backend.workflow.approve_plan(project_id, plan.content_hash, "researcher")
    backend.workflow.authorize_start(project_id, "researcher")

    bindings = {
        "potential_hash": "a" * 64,
        "mapping_hash": "b" * 64,
        "recipe_hash": "c" * 64,
        "profile_hash": "d" * 64,
        "model_contract_hash": "e" * 64,
        "resource_hash": "f" * 64,
    }
    structures = [
        {
            "material_key": key,
            "material_id": material_id,
            "formula": formula,
            "structure_hash": digest * 64,
        }
        for key, material_id, formula, digest in (
            ("al", "mp-1", "Al", "1"),
            ("al2cu", "mp-2", "Al2Cu", "2"),
            ("mg", "mp-3", "Mg", "3"),
        )
    ]
    attempts = []
    limits = ElasticReferenceQualification(max_force_eV_per_A=1e-6, max_iterations=2000)
    qualification_payload = (
        {"reference_qualification": limits.model_dump(mode="json")} if custom_limits else {}
    )
    for item in structures:
        input_hash = content_hash(
            {
                "stage": "reference_relax",
                "material_key": item["material_key"],
                "structure_hash": item["structure_hash"],
                "bindings": bindings,
                **qualification_payload,
            }
        )
        attempts.append(
            {
                "task_id": f"reference-relax-{item['material_key']}",
                "attempt_id": f"attempt-{item['material_key']}",
                "input_hash": input_hash,
                "static_report_hash": "4" * 64,
                "preflight_hash": "5" * 64,
            }
        )
    project_dir = StorageLayout(tmp_path).project_dir(project_id)
    project_dir.mkdir(parents=True, exist_ok=True)
    (project_dir / "elastic-preparation.json").write_text(
        json.dumps({"bindings": bindings, "structures": structures, "attempts": attempts}),
        encoding="utf-8",
    )

    missing_preflight = CodexBridge(backend).handle(
        CodexRequest(
            request_id="missing-preflight",
            intent=UserIntent(kind=IntentKind.RUN_UNTIL_PAUSE, project_id=project_id),
        )
    )
    assert not missing_preflight.ok
    assert missing_preflight.error is not None
    assert missing_preflight.error.code == "CAPABILITY_UNAVAILABLE"

    receipts = [
        {
            "task_id": item["task_id"],
            "report_id": item["preflight_hash"],
            "status": "passed",
            "input_hash": item["input_hash"],
            "model_hash": bindings["potential_hash"],
            "profile_hash": bindings["profile_hash"],
            "evidence_refs": [f"artifact://{item['attempt_id']}/log.lammps#sha256={'6' * 64}"],
        }
        for item in attempts
    ]
    for changed_field, changed_value in (
        ("status", "failed"),
        ("profile_hash", "9" * 64),
        ("evidence_refs", []),
    ):
        invalid = [dict(item) for item in receipts]
        invalid[0][changed_field] = changed_value
        (project_dir / "elastic-preparation.json").write_text(
            json.dumps(
                {
                    "bindings": bindings,
                    "structures": structures,
                    "attempts": attempts,
                    "preflight_receipts": invalid,
                }
            ),
            encoding="utf-8",
        )
        rejected = CodexBridge(backend).handle(
            CodexRequest(
                request_id=f"invalid-{changed_field}",
                intent=UserIntent(kind=IntentKind.RUN_UNTIL_PAUSE, project_id=project_id),
            )
        )
        assert not rejected.ok
        assert rejected.error is not None
        assert rejected.error.code == "CAPABILITY_UNAVAILABLE"
    (project_dir / "elastic-preparation.json").write_text(
        json.dumps(
            {
                "bindings": bindings,
                "structures": structures,
                "attempts": attempts,
                "preflight_receipts": receipts,
                **qualification_payload,
            }
        ),
        encoding="utf-8",
    )

    response = CodexBridge(backend).handle(
        CodexRequest(
            request_id="prepare-elastic",
            intent=UserIntent(kind=IntentKind.RUN_UNTIL_PAUSE, project_id=project_id),
        )
    )

    assert response.ok is True
    assert response.result is not None
    assert response.result["phase"] == "submission_review"
    assert response.result["stage"] == "reference_relax"
    assert response.result["submitted_count"] == 0
    assert len(response.result["task_ids"]) == 3
    manifest = artifacts.read(
        project_id, ResearchArtifactType.SUBMISSION, response.result["manifest_version"]
    )
    assert manifest is not None
    expected_limits = limits if custom_limits else ElasticReferenceQualification()
    assert manifest.content["reference_qualification"] == expected_limits.model_dump(mode="json")
    event_types = [event.event_type for event in backend.workflow.event_store.read(project_id)]
    assert EventType.EXECUTION_STARTED not in event_types

    backend.workflow.approve_submission(
        project_id,
        response.result["manifest_version"],
        response.result["manifest_hash"],
        "researcher",
    )
    (project_dir / "execution-status.json").write_text(
        json.dumps(
            {
                "phase": "output_complete_awaiting_scientific_acceptance",
                "total_count": 3,
                "active_count": 0,
                "unsubmitted_count": 0,
                "scheduler_success_count": 3,
                "scheduler_failure_count": 0,
                "needs_attention_count": 0,
                "output_complete_count": 3,
                "scientifically_accepted_count": 0,
                "refill_paused": False,
            }
        ),
        encoding="utf-8",
    )
    premature = CodexBridge(backend).handle(
        CodexRequest(
            request_id="premature-elastic-status",
            intent=UserIntent(kind=IntentKind.RUN_UNTIL_PAUSE, project_id=project_id),
        )
    )
    assert not premature.ok
    state = backend.workflow.status(project_id)
    backend.workflow.event_store.append(
        make_event(
            project_id,
            state.revision + 1,
            EventType.EXECUTION_STARTED,
            "test-execution",
            {},
            previous_hash=state.last_event_hash,
        ),
        expected_revision=state.revision,
    )
    reported = CodexBridge(backend).handle(
        CodexRequest(
            request_id="read-elastic-status",
            intent=UserIntent(kind=IntentKind.RUN_UNTIL_PAUSE, project_id=project_id),
        )
    )
    assert reported.ok
    assert reported.result is not None
    assert reported.result["scheduler_status"] == "completed"
    assert reported.result["output_status"] == "complete"
    assert reported.result["scientific_status"] == "awaiting_review"
