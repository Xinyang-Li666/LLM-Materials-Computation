from datetime import UTC, datetime, timedelta
from pathlib import Path

from llm_materials.codex_bridge import CodexBridge, CodexRequest, IntentKind, UserIntent
from llm_materials.execution.ledger import ExecutionLedger
from llm_materials.execution.models import (
    ExecutionAttempt,
    ExecutionTask,
    NormalizedExecutionState,
    ResourceUsage,
)
from llm_materials.execution.window import SlidingWindowController
from llm_materials.execution.worker import BackendObservation, ExecutionWorker
from llm_materials.runtime import RuntimeSettings, build_runtime


def _request(index: int, kind: IntentKind, project: str, **values: object) -> CodexRequest:
    return CodexRequest(
        request_id=f"recovery-{index}",
        intent=UserIntent(kind=kind, project_id=project, **values),
    )


def test_runtime_restart_recovers_authoritative_draft_without_model_call(
    tmp_path: Path,
) -> None:
    project = "restart-draft"
    first = CodexBridge(build_runtime(RuntimeSettings(data_root=tmp_path), environ={}))
    created = first.handle(
        _request(1, IntentKind.CREATE, project, actor="researcher")
    )
    assert created.ok

    restarted = CodexBridge(build_runtime(RuntimeSettings(data_root=tmp_path), environ={}))
    resumed = restarted.handle(_request(2, IntentKind.RESUME, project))
    repeated = restarted.handle(_request(3, IntentKind.RESUME, project))

    assert resumed.ok and resumed.result == repeated.result
    assert resumed.result is not None and resumed.result["phase"] == "draft"


def test_process_restart_reconciles_three_submission_states_without_new_attempt(
    tmp_path: Path,
) -> None:
    ledger_path = tmp_path / "execution.sqlite3"
    first_ledger = ExecutionLedger(ledger_path)
    attempts = []
    for index, label in enumerate(("prepared", "receipted", "receipt-lost"), start=1):
        task_id = f"task-{label}"
        attempt_id = f"attempt-{label}"
        first_ledger.register_task(
            ExecutionTask(
                task_id=task_id,
                run_id="run-1",
                command="lmp -in in.lammps",
                work_path=f"runs/{label}",
                forward_files=["in.lammps"],
                backward_files=["log.lammps"],
                expected_outputs=["log.lammps"],
                input_hash="a" * 64,
                approval_hash="b" * 64,
                dependencies=[],
            )
        )
        item = ExecutionAttempt(
            attempt_id=attempt_id,
            task_id=task_id,
            submission_hash=f"{index:x}" * 40,
            job_hash=f"{index + 3:x}" * 40,
            scheduler_job_id=None,
            cluster_id="cluster-a",
            raw_state="unsubmitted",
            normalized_state=NormalizedExecutionState.UNSUBMITTED,
            retry_index=0,
            reserved_budget=ResourceUsage(cpu_hours=1),
            used_budget=ResourceUsage(),
        )
        first_ledger.record_attempt(item)
        attempts.append(item)

    remote_jobs: dict[str, str] = {}
    submits: list[str] = []

    class LocalBackend:
        def submit(self, item: ExecutionAttempt) -> BackendObservation:
            submits.append(item.attempt_id)
            job_id = f"job-{item.attempt_id}"
            remote_jobs[item.attempt_id] = job_id
            return BackendObservation(job_id, "waiting")

        def reconcile(self, item: ExecutionAttempt) -> BackendObservation:
            return BackendObservation(remote_jobs[item.attempt_id], "waiting")

        def reconcile_intent(self, item, intent):  # type: ignore[no-untyped-def]
            del intent
            job_id = remote_jobs.get(item.attempt_id)
            return None if job_id is None else BackendObservation(job_id, "waiting")

    before = datetime(2026, 1, 1, tzinfo=UTC)
    first_worker = ExecutionWorker(
        "first-process", first_ledger, LocalBackend(), lease_seconds=1
    )
    assert first_worker.run_once("attempt-receipted", now=before)
    old_lease = first_ledger.acquire_lease(
        "attempt-receipt-lost",
        "first-process",
        now=before,
        expires_at=before + timedelta(seconds=1),
    )
    assert old_lease is not None
    first_ledger.record_submission_intent(attempts[2], lease_token=old_lease)
    remote_jobs["attempt-receipt-lost"] = "job-attempt-receipt-lost"

    restored_ledger = ExecutionLedger(ledger_path)
    restored_worker = ExecutionWorker("second-process", restored_ledger, LocalBackend())
    controller = SlidingWindowController(
        restored_worker, max_unfinished=2, lock_path=tmp_path / "window.lock"
    )
    status = controller.run_cycle(
        [item.attempt_id for item in attempts], reconcile_only=True
    )

    assert submits == ["attempt-receipted"]
    assert status.unsubmitted_count == 1
    assert restored_worker.status("attempt-prepared").scheduler_job_id is None
    assert restored_worker.status("attempt-receipted").scheduler_job_id == (
        "job-attempt-receipted"
    )
    assert restored_worker.status("attempt-receipt-lost").scheduler_job_id == (
        "job-attempt-receipt-lost"
    )
    assert all(
        [stored.attempt_id for stored in restored_ledger.attempts_for_task(item.task_id)]
        == [item.attempt_id]
        for item in attempts
    )
