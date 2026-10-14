from __future__ import annotations

from pathlib import Path

import pytest
from llm_materials.storage.event_store import EventStore
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.events import EventType, make_event
from llm_materials.workflow.orchestration import (
    ActionLedger,
    ActionPhase,
    BudgetExhausted,
    CapabilityUnavailable,
    OrchestrationAction,
    ResearchOrchestrator,
    ScientificConflict,
    StepValidationError,
)
from llm_materials.workflow.ports import StepStatus, WorkflowStepResult
from llm_materials.workflow.service import WorkflowService
from llm_materials.workflow.states import ProjectState, WorkflowPhase
from llm_materials.workflow.views import PauseCode, PendingApproval


def workflow(tmp_path: Path, phase: str = "draft") -> WorkflowService:
    layout = StorageLayout(tmp_path)
    store = EventStore(layout)
    service = WorkflowService(store)
    service.create_project("project-1", "researcher")
    sequences = {
        "draft": [],
        "ready": [
            EventType.DESIGN_APPROVED,
            EventType.PLAN_APPROVED,
            EventType.START_AUTHORIZED,
        ],
        "reasoning": [
            EventType.DESIGN_APPROVED,
            EventType.PLAN_APPROVED,
            EventType.START_AUTHORIZED,
            EventType.PREPARATION_STARTED,
            EventType.EXECUTION_STARTED,
            EventType.EXECUTION_COMPLETED,
            EventType.ANALYSIS_STARTED,
            EventType.REASONING_STARTED,
        ],
    }
    for event_type in sequences[phase]:
        events = store.read("project-1")
        store.append(
            make_event(
                "project-1",
                events[-1].revision + 1,
                event_type,
                "test",
                {},
                previous_hash=events[-1].event_hash,
            ),
            expected_revision=events[-1].revision,
        )
    return service


def success(ref: str):
    def run() -> WorkflowStepResult:
        return WorkflowStepResult(status=StepStatus.COMPLETED, output_refs=(ref,))

    return run


def test_runs_safe_steps_until_first_human_gate_and_recovers_without_chat(
    tmp_path: Path,
) -> None:
    service = workflow(tmp_path, "ready")
    calls: list[str] = []

    def provider(state: ProjectState, intent):  # type: ignore[no-untyped-def]
        del intent
        if state.phase is WorkflowPhase.READY:
            return OrchestrationAction(
                action_id="prepare-1",
                name="prepare",
                event_type=EventType.PREPARATION_STARTED,
                actor="agent",
                inputs={"contract": "hash-1"},
                execute=lambda: calls.append("prepare") or success("artifact://prep")(),
            )
        if state.phase is WorkflowPhase.PREPARING:
            return OrchestrationAction(
                action_id="package-1",
                name="submission-package",
                event_type=EventType.SUBMISSION_PACKAGE_READY,
                actor="agent",
                inputs={"prep": "artifact://prep"},
                execute=lambda: calls.append("package") or success("artifact://manifest")(),
                pause_after=PauseCode.APPROVAL_REQUIRED,
                pending_approval=PendingApproval(
                    artifact_type="submission",
                    artifact_version=1,
                    artifact_hash="a" * 64,
                    proposed_action="submit production job",
                ),
            )
        return None

    orchestrator = ResearchOrchestrator(
        service,
        ActionLedger(StorageLayout(tmp_path)),
        provider,
    )

    first = orchestrator.run_until_pause("project-1", None)
    resumed = orchestrator.run_until_pause("project-1", None)

    assert first.phase is WorkflowPhase.SUBMISSION_REVIEW
    assert first.pause_code is PauseCode.APPROVAL_REQUIRED
    assert calls == ["prepare", "package"]
    assert resumed.phase is WorkflowPhase.SUBMISSION_REVIEW
    assert calls == ["prepare", "package"]


def test_action_ledger_is_idempotent_and_detects_changed_inputs(tmp_path: Path) -> None:
    ledger = ActionLedger(StorageLayout(tmp_path))
    result = WorkflowStepResult(status=StepStatus.COMPLETED, output_refs=("artifact://one",))

    first = ledger.record("project-1", "action-1", {"input": 1}, 2, result)
    repeated = ledger.record("project-1", "action-1", {"input": 1}, 2, result)

    assert repeated == first
    assert first.input_hash and first.expected_revision == 2
    assert first.output_refs == ("artifact://one",)
    with pytest.raises(ScientificConflict):
        ledger.record("project-1", "action-1", {"input": 2}, 2, result)


def test_action_intent_is_durable_before_execution_and_not_replayed(
    tmp_path: Path,
) -> None:
    ledger = ActionLedger(StorageLayout(tmp_path))
    intent = ledger.begin(
        "project-1",
        "action-1",
        "preparing",
        {"input": 1},
        2,
        recovery_ref="recovery://action-1",
    )

    recovered = ActionLedger(StorageLayout(tmp_path)).get("project-1", "action-1")

    assert recovered == intent
    assert recovered is not None
    assert recovered.phase is ActionPhase.INTENT
    assert recovered.result is None


def test_unique_temporary_files_survive_competing_action_writes(tmp_path: Path) -> None:
    ledger = ActionLedger(StorageLayout(tmp_path))
    intent = ledger.begin("project-1", "action-1", "preparing", {"input": 1}, 2)
    result = WorkflowStepResult(status=StepStatus.COMPLETED, output_refs=("artifact://one",))

    completed = ledger.complete("project-1", intent, result)

    assert completed.phase is ActionPhase.COMPLETED
    assert completed.result == result
    assert not list((tmp_path / "projects" / "project-1" / "actions").glob("*.tmp"))


def test_crash_after_effect_leaves_intent_and_does_not_replay_action(
    tmp_path: Path,
) -> None:
    service = workflow(tmp_path, "ready")
    ledger = ActionLedger(StorageLayout(tmp_path))
    calls: list[str] = []

    def provider(state: ProjectState, intent):  # type: ignore[no-untyped-def]
        del intent
        return OrchestrationAction(
            action_id="external-1",
            name="external",
            event_type=EventType.PREPARATION_STARTED,
            actor="agent",
            inputs={"revision": state.revision},
            execute=lambda: calls.append("executed") or success("artifact://one")(),
        )

    original_complete = ledger.complete

    def interrupt(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise RuntimeError("simulated interruption")

    ledger.complete = interrupt  # type: ignore[method-assign]
    first = ResearchOrchestrator(service, ledger, provider).run_until_pause(
        "project-1", None
    )
    ledger.complete = original_complete  # type: ignore[method-assign]
    resumed = ResearchOrchestrator(service, ledger, provider).run_until_pause(
        "project-1", None
    )

    assert first.pause_code is PauseCode.TERMINAL_FAILURE
    assert resumed.pause_code is PauseCode.EXTERNAL_STATE_UNCERTAIN
    assert calls == ["executed"]


def test_completed_action_without_event_is_reused_after_restart(tmp_path: Path) -> None:
    service = workflow(tmp_path, "ready")
    ledger = ActionLedger(StorageLayout(tmp_path))
    state = service.status("project-1")
    result = success("artifact://prepared")()
    record = ledger.begin(
        "project-1", "prepare-1", state.phase.value, {"revision": state.revision}, state.revision
    )
    ledger.complete("project-1", record, result)
    calls: list[str] = []

    def provider(current: ProjectState, intent):  # type: ignore[no-untyped-def]
        del intent
        if current.phase is WorkflowPhase.READY:
            return OrchestrationAction(
                action_id="prepare-1",
                name="prepare",
                event_type=EventType.PREPARATION_STARTED,
                actor="agent",
                inputs={"revision": current.revision},
                execute=lambda: calls.append("replayed") or result,
            )
        return None

    resumed = ResearchOrchestrator(service, ledger, provider).run_until_pause(
        "project-1", None
    )

    assert calls == []
    assert "prepare" in resumed.completed_steps
    assert service.status("project-1").phase is WorkflowPhase.PREPARING


def test_max_steps_returns_recoverable_budget_pause(tmp_path: Path) -> None:
    service = workflow(tmp_path, "reasoning")

    def provider(state: ProjectState, intent):  # type: ignore[no-untyped-def]
        del intent
        return OrchestrationAction(
            action_id=f"propose-{state.revision}",
            name="propose",
            event_type=EventType.NEXT_ACTION_PROPOSED,
            actor="agent",
            inputs={"revision": state.revision},
            execute=success(f"artifact://proposal/{state.revision}"),
        )

    result = ResearchOrchestrator(
        service, ActionLedger(StorageLayout(tmp_path)), provider
    ).run_until_pause("project-1", None, max_steps=2)

    assert result.pause_code is PauseCode.BUDGET_EXHAUSTED
    assert result.phase is WorkflowPhase.REASONING
    assert result.requires_user_action is False


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (CapabilityUnavailable("missing"), PauseCode.CAPABILITY_UNAVAILABLE),
        (BudgetExhausted("budget"), PauseCode.BUDGET_EXHAUSTED),
        (StepValidationError("invalid"), PauseCode.VALIDATION_FAILED),
        (ScientificConflict("conflict"), PauseCode.SCIENTIFIC_CONFLICT),
    ],
)
def test_step_failures_map_to_stable_pause_codes(
    tmp_path: Path,
    error: RuntimeError,
    code: PauseCode,
) -> None:
    service = workflow(tmp_path)

    def fail() -> WorkflowStepResult:
        raise error

    def provider(state: ProjectState, intent):  # type: ignore[no-untyped-def]
        del intent
        return OrchestrationAction(
            action_id="fail-1",
            name="fail",
            event_type=EventType.DESIGN_DRAFTED,
            actor="agent",
            inputs={},
            execute=fail,
        )

    result = ResearchOrchestrator(
        service, ActionLedger(StorageLayout(tmp_path)), provider
    ).run_until_pause("project-1", None)

    assert result.pause_code is code
