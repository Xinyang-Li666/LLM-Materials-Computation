from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from llm_materials.analysis.elastic import (
    ElasticAnalysisParameters,
    ElasticObservation,
    analyze_elastic_tensor,
)
from llm_materials.codex_bridge import CodexBridge, CodexRequest, IntentKind, UserIntent
from llm_materials.runtime import RuntimeOverrides, RuntimeSettings, build_runtime
from llm_materials.workflow.artifacts import ResearchArtifactStore, ResearchArtifactType
from llm_materials.workflow.discussion import PlannedArtifact
from llm_materials.workflow.events import EventType, make_event
from llm_materials.workflow.states import WorkflowPhase
from llm_materials.workflow.views import ModelSourceSummary
from scientific_reasoning.models import PermissionLevel


class FixturePlanning:
    def __init__(self, artifacts: ResearchArtifactStore) -> None:
        self.artifacts = artifacts

    def generate_design(self, state, permission_level: PermissionLevel):  # type: ignore[no-untyped-def]
        assert permission_level is PermissionLevel.L1
        artifact = self.artifacts.write(
            state.project_id,
            ResearchArtifactType.DESIGN,
            self.artifacts.next_version(state.project_id, ResearchArtifactType.DESIGN),
            {
                "objective": "synthetic HfC elastic constants",
                "method": "DP-LAMMPS finite strain",
                "boundaries": ["local deterministic fixture", "no scientific conclusion"],
                "evidence_refs": ["knowledge://method/elastic"],
            },
        )
        return _planned(artifact)

    def generate_plan(self, design, *, design_approved, permission_level):  # type: ignore[no-untyped-def]
        assert design_approved and permission_level is PermissionLevel.L1
        artifact = self.artifacts.write(
            design.project_id,
            ResearchArtifactType.PLAN,
            self.artifacts.next_version(design.project_id, ResearchArtifactType.PLAN),
            {
                "steps": ["prepare", "submit", "collect", "analyze", "report"],
                "approval_gates": ["start", "submission"],
                "evidence_refs": ["knowledge://method/elastic"],
            },
        )
        return _planned(artifact)


def _planned(artifact):  # type: ignore[no-untyped-def]
    return PlannedArtifact(
        artifact=artifact,
        model_sources=(
            ModelSourceSummary(
                model_id="fixture-planning-model",
                role="planning",
                route_reason="CONTROLLED_E2E_OVERRIDE",
            ),
        ),
        evidence_refs=("knowledge://method/elastic",),
    )


class LocalPhaseAdapters:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.backend = None
        self.prepare_calls = 0
        self.submit_calls = 0

    def prepare(self, intent: UserIntent) -> object:
        self.prepare_calls += 1
        self._append(intent.project_id, EventType.PREPARATION_STARTED)
        self._append(intent.project_id, EventType.SUBMISSION_PACKAGE_READY)
        return {
            "phase": "submission_review",
            "manifest_version": 1,
            "manifest_hash": "a" * 64,
            "calculation_artifacts": ["artifact://inputs/elastic"],
            "evidence_refs": ["knowledge://method/elastic"],
        }

    def execute_to_report(self, intent: UserIntent) -> object:
        self.submit_calls += 1
        self._append(intent.project_id, EventType.EXECUTION_STARTED)
        self._append(intent.project_id, EventType.EXECUTION_COMPLETED)
        self._append(intent.project_id, EventType.ANALYSIS_STARTED)
        analysis = analyze_elastic_tensor(_observations(), ElasticAnalysisParameters())
        analysis_path = self.root / "analysis" / "elastic.json"
        analysis_path.parent.mkdir(parents=True, exist_ok=True)
        analysis_path.write_text(analysis.model_dump_json(indent=2), encoding="utf-8")
        self._append(intent.project_id, EventType.REASONING_STARTED)
        self._append(intent.project_id, EventType.REPORTING_STARTED)
        report_path = self.root / "reports" / "elastic-report.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(
                {
                    "model_sources": ["fixture-planning-model"],
                    "calculation_artifacts": ["artifact://analysis/elastic.json"],
                    "evidence_refs": ["knowledge://method/elastic"],
                    "terminal_status": analysis.terminal_status.value,
                    "limitations": ["synthetic local lifecycle; no Slurm or user DP binary"],
                    "next_recommendation": "request explicit approval for real elastic validation",
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        self._append(intent.project_id, EventType.PROJECT_COMPLETED)
        return {
            "phase": "completed",
            "analysis_ref": "artifact://analysis/elastic.json",
            "report_ref": "artifact://reports/elastic-report.json",
            "model_sources": ["fixture-planning-model"],
            "evidence_refs": ["knowledge://method/elastic"],
        }

    def _append(self, project_id: str, event_type: EventType) -> None:
        assert self.backend is not None
        workflow = self.backend.workflow
        state = workflow.status(project_id)
        event = make_event(
            project_id,
            state.revision + 1,
            event_type,
            "controlled-local-adapter",
            {},
            previous_hash=state.last_event_hash,
        )
        workflow.event_store.append(event, expected_revision=state.revision)


def _observations() -> tuple[ElasticObservation, ...]:
    values: list[ElasticObservation] = []
    for mode, modulus in enumerate((500.0, 500.0, 500.0, 175.0, 175.0, 175.0)):
        for strain in (-0.01, -0.005, 0.005, 0.01):
            values.append(
                ElasticObservation(
                    task_id=f"elastic-{mode}-{strain}",
                    engineering_strain=tuple(
                        strain if index == mode else 0.0 for index in range(6)
                    ),
                    stress_GPa=tuple(
                        modulus * strain if index == mode else 0.0
                        for index in range(6)
                    ),
                )
            )
    return tuple(values)


def _bridge(root: Path, adapters: LocalPhaseAdapters) -> CodexBridge:
    factory: Callable[[ResearchArtifactStore], FixturePlanning] = FixturePlanning
    backend = build_runtime(
        RuntimeSettings(data_root=root),
        overrides=RuntimeOverrides(
            planning_factory=factory,
            phase_operations={
                WorkflowPhase.READY: adapters.prepare,
                WorkflowPhase.READY_TO_SUBMIT: adapters.execute_to_report,
            },
        ),
    )
    adapters.backend = backend
    return CodexBridge(backend)


def _request(index: int, kind: IntentKind, project: str, **values: object) -> CodexRequest:
    return CodexRequest(
        request_id=f"request-{index}",
        intent=UserIntent(kind=kind, project_id=project, **values),
    )


def _approve(index: int, bridge: CodexBridge, project: str, stage: str, version: int, digest: str):  # type: ignore[no-untyped-def]
    return bridge.handle(
        _request(
            index,
            IntentKind.APPROVE,
            project,
            approval={
                "stage": stage,
                "artifact_version": version,
                "artifact_hash": digest,
                "actor": "researcher",
            },
        )
    )


def test_production_runtime_closes_local_elastic_workflow_without_preapproval_submit(
    tmp_path: Path,
) -> None:
    root = tmp_path / "state"
    adapters = LocalPhaseAdapters(root)
    bridge = _bridge(root, adapters)
    project = "codex-local-elastic"
    assert bridge.handle(_request(1, IntentKind.CREATE, project, actor="researcher")).ok
    design = bridge.handle(
        _request(
            2,
            IntentKind.DISCUSS,
            project,
            message="Study synthetic HfC elasticity.",
            payload={
                "confirmed_facts": {
                    "target": "determine elastic constants",
                    "system": "HfC bulk",
                    "property": "elastic constants",
                    "method": "DP-LAMMPS finite strain",
                    "boundaries": "declared synthetic potential domain",
                    "resources": "local controlled fixture",
                    "stop_conditions": "reviewed report",
                }
            },
        )
    )
    assert design.ok and design.result is not None
    _approve(3, bridge, project, "design", 1, str(design.result["artifact_hash"]))

    bridge = _bridge(root, adapters)
    plan = bridge.handle(_request(4, IntentKind.RUN_UNTIL_PAUSE, project))
    assert plan.ok and plan.result is not None
    _approve(5, bridge, project, "plan", 1, str(plan.result["artifact_hash"]))
    _approve(6, bridge, project, "start", 1, str(plan.result["artifact_hash"]))
    prepared = bridge.handle(_request(7, IntentKind.RUN_UNTIL_PAUSE, project))
    assert prepared.result is not None and prepared.result["phase"] == "submission_review"
    assert adapters.submit_calls == 0

    bridge = _bridge(root, adapters)
    paused = bridge.handle(_request(8, IntentKind.RUN_UNTIL_PAUSE, project))
    assert paused.result is not None and paused.result["paused"] is True
    assert adapters.prepare_calls == 1 and adapters.submit_calls == 0
    _approve(9, bridge, project, "submission", 1, "a" * 64)
    completed = bridge.handle(_request(10, IntentKind.RUN_UNTIL_PAUSE, project))

    assert completed.ok and completed.result is not None
    assert completed.result["phase"] == "completed"
    assert adapters.submit_calls == 1
    report = json.loads((root / "reports" / "elastic-report.json").read_text(encoding="utf-8"))
    assert report["model_sources"] == ["fixture-planning-model"]
    assert report["calculation_artifacts"] and report["evidence_refs"]

    bridge = _bridge(root, adapters)
    repeated = bridge.handle(_request(11, IntentKind.RUN_UNTIL_PAUSE, project))
    assert repeated.result is not None and repeated.result["phase"] == "completed"
    assert adapters.submit_calls == 1
