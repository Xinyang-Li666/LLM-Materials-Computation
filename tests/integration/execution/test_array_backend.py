import pytest
from dpdispatcher.utils.job_status import JobStatus
from llm_materials.execution.array_backend import DPDispatcherArrayBackend, FixedArrayController
from llm_materials.execution.batch import prepare_approved_batch
from llm_materials.execution.dispatcher import (
    DPDispatcherAdapter,
    PreparationError,
    execution_input_hash,
)
from llm_materials.execution.ledger import ExecutionLedger
from llm_materials.execution.models import (
    ExecutionProfile,
    ExecutionTask,
    ResourceRequest,
    profile_config_hash,
)
from llm_materials.execution.worker import ExecutionWorker, SubmissionUncertainError


@pytest.fixture
def array_setup(tmp_path):
    data = dict(
        profile_id="slurm-local",
        cluster_id="test",
        batch_type="Slurm",
        context_type="LocalContext",
        local_root="/srv/staging",
        remote_root="/scratch/jobs",
        queue_allowlist=["gpu"],
        backend_options={"retry_count": 0},
        credential_ref=None,
    )
    data["config_hash"] = profile_config_hash(data)
    profile = ExecutionProfile.model_validate(data)
    adapter = DPDispatcherAdapter(tmp_path, profile)
    ledger = ExecutionLedger(tmp_path / "ledger.sqlite")
    resources = ResourceRequest(
        nodes=1,
        cpu_per_node=1,
        gpu_per_node=1,
        memory_gb=1,
        walltime_minutes=5,
        queue="gpu",
        group_size=1,
        parallel_degree=1,
        environment_modules=[],
        source_files=[],
        environment_values={},
    )
    tasks = []
    for index in range(3):
        work = tmp_path / f"task-{index}"
        work.mkdir()
        (work / "input").write_text("run 0", encoding="utf-8")
        tasks.append(
            ExecutionTask(
                task_id=f"task-{index}",
                run_id="run",
                command="lmp -in input",
                execution_profile_id=profile.profile_id,
                execution_profile_hash=profile.config_hash,
                work_path=work.name,
                forward_files=["input"],
                backward_files=["output"],
                expected_outputs=["output"],
                input_hash=execution_input_hash(work, ["input"]),
                approval_hash="a" * 64,
                dependencies=[],
            )
        )
    attempts = prepare_approved_batch(
        tuple(tasks), resources=resources, preflight_hash="b" * 64, adapter=adapter, ledger=ledger
    )
    return adapter, ledger, attempts


def test_array_has_one_throttled_job_and_persisted_element_mapping(array_setup):
    adapter, ledger, attempts = array_setup
    backend = DPDispatcherArrayBackend(
        adapter, attempts, max_running=2, ledger=ledger, strategy_authorizer=lambda contract: None
    )
    script = backend.submission.machine.gen_script(backend._job)
    assert script.count("#SBATCH --array=") == 1
    assert "#SBATCH --array=0-2%2" in script
    assert "#SBATCH --job-name=materials-array-3-" in script
    assert len(set(backend.indices.values())) == 3
    restored = DPDispatcherArrayBackend(adapter, attempts, max_running=2, ledger=ledger)
    assert restored.indices == backend.indices
    assert restored.submission.submission_hash == backend.submission.submission_hash
    with pytest.raises(ValueError, match="another array"):
        DPDispatcherArrayBackend(adapter, attempts, max_running=1, ledger=ledger)


def test_submits_once_validates_all_and_queries_individual_elements(array_setup, monkeypatch):
    adapter, ledger, attempts = array_setup
    backend = DPDispatcherArrayBackend(
        adapter, attempts, max_running=2, ledger=ledger, strategy_authorizer=lambda contract: None
    )
    calls, checked, queried = [], [], []
    monkeypatch.setattr(adapter, "validate_prepared", checked.append)

    def submit(**kwargs):
        assert set(checked) == {item.attempt_id for item in attempts}
        calls.append(kwargs)
        backend._job.job_id = "8123"

    def status(job):
        queried.append((job.job_id, len(job.job_task_list)))
        return JobStatus.running

    monkeypatch.setattr(backend.submission, "run_submission", submit)
    monkeypatch.setattr(backend.submission.machine, "check_status", status)
    for attempt in attempts:
        result = backend.submit(attempt)
        assert result.scheduler_job_id.startswith("8123_")
    assert calls == [{"exit_on_submit": True, "clean": False}]
    assert len(checked) == 3
    assert len({receipt for receipt, count in queried}) == 3
    assert all(count == 1 for receipt, count in queried)
    backend.reconcile(attempts[0])
    assert len(checked) == 3  # polling does not re-hash inputs


def test_uncertain_array_cannot_be_submitted_by_another_member(array_setup, monkeypatch):
    adapter, ledger, attempts = array_setup
    backend = DPDispatcherArrayBackend(
        adapter, attempts, max_running=2, ledger=ledger, strategy_authorizer=lambda contract: None
    )

    def lose_receipt(**kwargs):
        raise ConnectionError("lost receipt")

    monkeypatch.setattr(backend.submission, "run_submission", lose_receipt)
    with pytest.raises(SubmissionUncertainError):
        backend.submit(attempts[0])
    restored = DPDispatcherArrayBackend(adapter, attempts, max_running=2, ledger=ledger)
    with pytest.raises(SubmissionUncertainError, match="prior intent"):
        restored.submit(attempts[1])


def test_input_change_in_later_member_blocks_whole_array(array_setup):
    adapter, ledger, attempts = array_setup
    backend = DPDispatcherArrayBackend(
        adapter, attempts, max_running=2, ledger=ledger, strategy_authorizer=lambda contract: None
    )
    (adapter.workspace_root / "task-2" / "input").write_text("changed", encoding="utf-8")
    with pytest.raises(PreparationError, match="input hash changed"):
        backend.submit(attempts[0])
    assert not (backend.directory / "intent.json").exists()


def test_array_submit_requires_strategy_approval(array_setup):
    adapter, ledger, attempts = array_setup
    backend = DPDispatcherArrayBackend(adapter, attempts, max_running=2, ledger=ledger)
    with pytest.raises(ValueError, match="approval verification"):
        backend.submit(attempts[0])
    assert not (backend.directory / "intent.json").exists()


@pytest.mark.parametrize("diagnostics_only", [False, True])
def test_download_uses_one_member_in_array_context(array_setup, monkeypatch, diagnostics_only):
    adapter, ledger, attempts = array_setup
    backend = DPDispatcherArrayBackend(adapter, attempts, max_running=2, ledger=ledger)
    backend._job.job_id = "8123"
    backend._checkpoint()
    monkeypatch.setattr(
        backend.submission.machine,
        "check_status",
        lambda job: JobStatus.terminated if diagnostics_only else JobStatus.finished,
    )
    downloaded = []
    context = backend.submission.machine.context
    monkeypatch.setattr(
        context,
        "download",
        lambda submission, **options: downloaded.append(
            (
                str(context.remote_root),
                [item.task_work_path for item in submission.belonging_tasks],
                options,
            )
        ),
    )
    path = backend.download_outputs(attempts[1].attempt_id, diagnostics_only=diagnostics_only)
    assert path == adapter.workspace_root / "task-1"
    assert downloaded == [
        (
            backend.remote_root,
            ["task-1"],
            {"check_exists": True, "mark_failure": False} if diagnostics_only else {},
        )
    ]


def test_fixed_controller_records_all_receipts_even_when_first_element_failed(
    array_setup, monkeypatch
):
    adapter, ledger, attempts = array_setup
    backend = DPDispatcherArrayBackend(
        adapter, attempts, max_running=2, ledger=ledger, strategy_authorizer=lambda contract: None
    )

    def submit(**kwargs):
        backend._job.job_id = "8123"

    monkeypatch.setattr(backend.submission, "run_submission", submit)
    first = backend.indices[attempts[0].attempt_id]
    monkeypatch.setattr(
        backend.submission.machine,
        "check_status",
        lambda job: JobStatus.terminated if job.job_id == f"8123_{first}" else JobStatus.waiting,
    )
    worker = ExecutionWorker("array-worker", ledger, backend)
    ids = [item.attempt_id for item in attempts]
    controller = FixedArrayController(
        worker, attempt_ids=ids, lock_path=adapter.workspace_root / "cycle.lock"
    )
    result = controller.run_cycle(ids)
    assert result.unsubmitted_count == 0
    assert result.refill_paused
    assert {ledger.get_attempt(item).scheduler_job_id for item in ids} == {
        "8123_0",
        "8123_1",
        "8123_2",
    }
