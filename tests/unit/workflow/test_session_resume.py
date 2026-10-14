from datetime import UTC, datetime, timedelta

from llm_materials.analysis.models import TerminalStatus
from llm_materials.contracts.execution import ApprovalStage
from llm_materials.execution.models import NormalizedExecutionState
from llm_materials.workflow.resume import (
    AnalysisResumeItem,
    ApprovalVersion,
    AuthoritativeSessionData,
    CancellationSyncState,
    NextActionResumeItem,
    PendingQuestion,
    ReconciliationStatus,
    SessionStateReader,
    TaskResumeItem,
)

NOW = datetime(2026, 9, 17, 12, tzinfo=UTC)


class FakeSource:
    def __init__(self, data: AuthoritativeSessionData) -> None:
        self.data = data
        self.loaded_projects: list[str] = []

    def load(self, project_id: str) -> AuthoritativeSessionData:
        self.loaded_projects.append(project_id)
        return self.data


def data(
    *,
    cache_updated_at: datetime = NOW,
    tasks: tuple[TaskResumeItem, ...] | None = None,
) -> AuthoritativeSessionData:
    return AuthoritativeSessionData(
        project_id="project-hfc",
        event_revision=12,
        last_event_hash="a" * 64,
        approvals=(
            ApprovalVersion(
                stage=ApprovalStage.DESIGN,
                artifact_version=2,
                artifact_hash="b" * 64,
            ),
            ApprovalVersion(
                stage=ApprovalStage.PLAN,
                artifact_version=3,
                artifact_hash="c" * 64,
            ),
            ApprovalVersion(
                stage=ApprovalStage.SUBMISSION,
                artifact_version=1,
                artifact_hash="d" * 64,
            ),
        ),
        tasks=tasks
        or (
            TaskResumeItem(
                task_id="elastic-01",
                normalized_state=NormalizedExecutionState.RUNNING,
                scheduler_job_id="182001",
                failure_code=None,
                last_local_sequence=4,
                observed_remote_sequence=5,
                cancellation_state=CancellationSyncState.NONE,
            ),
            TaskResumeItem(
                task_id="elastic-02",
                normalized_state=NormalizedExecutionState.FAILED,
                scheduler_job_id="182002",
                failure_code="LAMMPS_NONZERO_EXIT",
                last_local_sequence=7,
                observed_remote_sequence=7,
                cancellation_state=CancellationSyncState.NONE,
            ),
        ),
        analyses=(
            AnalysisResumeItem(
                analysis_id="analysis-old",
                terminal_status=TerminalStatus.INCONCLUSIVE,
                completed_at=NOW - timedelta(hours=2),
                artifact_ref="artifact://analysis/old.json",
            ),
            AnalysisResumeItem(
                analysis_id="analysis-new",
                terminal_status=TerminalStatus.PROVISIONAL_RESULT,
                completed_at=NOW - timedelta(hours=1),
                artifact_ref="artifact://analysis/new.json",
            ),
        ),
        pending_questions=(
            PendingQuestion(
                question_id="question-01",
                text="Should the failed strain point be rerun?",
                decision_ref="decision://rerun-strain",
            ),
        ),
        next_action=NextActionResumeItem(
            proposal_id="proposal-01",
            action="resubmit_missing_task",
            status="user_review_pending",
        ),
        reasoning_phase="knowledge_synthesis_complete",
        model_sources=("planner:gpt-planning", "analyst:gpt-analysis"),
        cache_updated_at=cache_updated_at,
    )


def test_new_session_summary_reads_persistent_state_not_chat_history() -> None:
    source = FakeSource(data())

    summary = SessionStateReader(source, now=lambda: NOW).read("project-hfc")

    assert source.loaded_projects == ["project-hfc"]
    assert summary.authoritative_revision == 12
    assert tuple(item.stage for item in summary.approved_versions) == (
        ApprovalStage.DESIGN,
        ApprovalStage.PLAN,
        ApprovalStage.SUBMISSION,
    )
    assert tuple(item.task_id for item in summary.active_tasks) == ("elastic-01",)
    assert tuple(item.task_id for item in summary.failed_tasks) == ("elastic-02",)
    assert tuple(item.analysis_id for item in summary.recent_analyses) == (
        "analysis-new",
        "analysis-old",
    )
    assert summary.pending_questions[0].question_id == "question-01"
    assert summary.next_action is not None
    assert summary.next_action.proposal_id == "proposal-01"
    assert summary.reasoning_phase == "knowledge_synthesis_complete"
    assert summary.model_sources == (
        "planner:gpt-planning",
        "analyst:gpt-analysis",
    )
    assert summary.reconciliation_status is ReconciliationStatus.CURRENT


def test_server_event_sequence_gap_is_shown_as_reconciliation_required() -> None:
    gap_task = TaskResumeItem(
        task_id="elastic-gap",
        normalized_state=NormalizedExecutionState.RUNNING,
        scheduler_job_id="182003",
        failure_code=None,
        last_local_sequence=4,
        observed_remote_sequence=7,
        cancellation_state=CancellationSyncState.NONE,
    )

    summary = SessionStateReader(FakeSource(data(tasks=(gap_task,))), now=lambda: NOW).read(
        "project-hfc"
    )

    assert summary.reconciliation_status is ReconciliationStatus.REQUIRED
    assert summary.reconciliation_issues[0].code == "SERVER_EVENT_SEQUENCE_GAP"
    assert summary.reconciliation_issues[0].task_id == "elastic-gap"


def test_unconfirmed_cancellation_is_not_reported_as_cancelled() -> None:
    cancelling = TaskResumeItem(
        task_id="elastic-cancel",
        normalized_state=NormalizedExecutionState.RUNNING,
        scheduler_job_id="182004",
        failure_code=None,
        last_local_sequence=3,
        observed_remote_sequence=3,
        cancellation_state=CancellationSyncState.REQUESTED,
    )

    summary = SessionStateReader(FakeSource(data(tasks=(cancelling,))), now=lambda: NOW).read(
        "project-hfc"
    )

    assert summary.active_tasks[0].normalized_state is NormalizedExecutionState.RUNNING
    assert summary.reconciliation_status is ReconciliationStatus.REQUIRED
    assert summary.reconciliation_issues[0].code == "CANCELLATION_UNCONFIRMED"


def test_stale_local_cache_is_explicitly_marked_for_reconciliation() -> None:
    stale = data(cache_updated_at=NOW - timedelta(minutes=31))

    summary = SessionStateReader(
        FakeSource(stale),
        now=lambda: NOW,
        max_cache_age=timedelta(minutes=30),
    ).read("project-hfc")

    assert summary.reconciliation_status is ReconciliationStatus.REQUIRED
    assert any(item.code == "LOCAL_CACHE_STALE" for item in summary.reconciliation_issues)
