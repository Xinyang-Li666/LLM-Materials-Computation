import pytest
from llm_materials.workflow.events import EventType, make_event
from llm_materials.workflow.states import InvalidTransition, WorkflowPhase, fold_events


def event_chain(event_types: list[EventType]):
    events = []
    previous_hash = None
    for revision, event_type in enumerate(event_types, start=1):
        event = make_event(
            "project-1",
            revision,
            event_type,
            "user",
            {},
            previous_hash=previous_hash,
        )
        events.append(event)
        previous_hash = event.event_hash
    return events


def test_complete_workflow_can_be_folded() -> None:
    events = event_chain(
        [
            EventType.PROJECT_CREATED,
            EventType.DESIGN_APPROVED,
            EventType.PLAN_APPROVED,
            EventType.START_AUTHORIZED,
            EventType.PREPARATION_STARTED,
            EventType.EXECUTION_STARTED,
            EventType.ANALYSIS_STARTED,
            EventType.REPORTING_STARTED,
            EventType.PROJECT_COMPLETED,
        ]
    )

    state = fold_events(events)

    assert state.phase is WorkflowPhase.COMPLETED
    assert state.revision == 9


def test_illegal_phase_jump_is_rejected() -> None:
    events = event_chain([EventType.PROJECT_CREATED, EventType.EXECUTION_STARTED])

    with pytest.raises(InvalidTransition):
        fold_events(events)


def test_execution_complete_does_not_imply_scientific_completion() -> None:
    events = event_chain(
        [
            EventType.PROJECT_CREATED,
            EventType.DESIGN_APPROVED,
            EventType.PLAN_APPROVED,
            EventType.START_AUTHORIZED,
            EventType.PREPARATION_STARTED,
            EventType.EXECUTION_STARTED,
            EventType.EXECUTION_COMPLETED,
        ]
    )

    assert fold_events(events).phase is WorkflowPhase.EXECUTION_COMPLETED


def test_completed_execution_can_review_a_new_plan_without_authorizing_submission():
    events = event_chain([
        EventType.PROJECT_CREATED, EventType.DESIGN_APPROVED, EventType.PLAN_APPROVED,
        EventType.START_AUTHORIZED, EventType.PREPARATION_STARTED,
        EventType.EXECUTION_STARTED, EventType.EXECUTION_COMPLETED, EventType.PLAN_DRAFTED,
    ])
    assert fold_events(events).phase is WorkflowPhase.PLAN_REVIEW
    with pytest.raises(InvalidTransition):
        fold_events(
            event_chain([event.event_type for event in events] + [EventType.EXECUTION_STARTED])
        )


def test_new_review_submission_and_reasoning_phases_fold_in_order() -> None:
    events = event_chain(
        [
            EventType.PROJECT_CREATED,
            EventType.DESIGN_DRAFTED,
            EventType.DESIGN_APPROVED,
            EventType.PLAN_DRAFTED,
            EventType.PLAN_APPROVED,
            EventType.START_AUTHORIZED,
            EventType.PREPARATION_STARTED,
            EventType.SUBMISSION_PACKAGE_READY,
            EventType.SUBMISSION_APPROVED,
            EventType.EXECUTION_STARTED,
            EventType.EXECUTION_COMPLETED,
            EventType.ANALYSIS_STARTED,
            EventType.REASONING_STARTED,
            EventType.NEXT_ACTION_PROPOSED,
        ]
    )

    assert fold_events(events).phase is WorkflowPhase.REASONING


def test_drafts_pause_in_explicit_review_phases() -> None:
    design = event_chain([EventType.PROJECT_CREATED, EventType.DESIGN_DRAFTED])
    plan = event_chain(
        [
            EventType.PROJECT_CREATED,
            EventType.DESIGN_DRAFTED,
            EventType.DESIGN_APPROVED,
            EventType.PLAN_DRAFTED,
        ]
    )
    submission = event_chain(
        [
            EventType.PROJECT_CREATED,
            EventType.DESIGN_APPROVED,
            EventType.PLAN_APPROVED,
            EventType.START_AUTHORIZED,
            EventType.PREPARATION_STARTED,
            EventType.SUBMISSION_PACKAGE_READY,
        ]
    )

    assert fold_events(design).phase is WorkflowPhase.DESIGN_REVIEW
    assert fold_events(plan).phase is WorkflowPhase.PLAN_REVIEW
    assert fold_events(submission).phase is WorkflowPhase.SUBMISSION_REVIEW
