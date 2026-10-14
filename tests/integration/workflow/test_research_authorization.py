from types import SimpleNamespace

import pytest
from llm_materials.codex_bridge import CodexBridge, CodexRequest, IntentKind, UserIntent
from llm_materials.contracts.decision import ResourceCost
from llm_materials.execution.dispatcher import execution_task_hash
from llm_materials.execution.ledger import ExecutionLedger
from llm_materials.execution.models import (
    BatchType,
    ExecutionAttempt,
    ExecutionTask,
    NormalizedExecutionState,
    ResourceUsage,
)
from llm_materials.execution.strategy import ExecutionStrategyRequest
from llm_materials.execution.worker import BackendObservation
from llm_materials.runtime import RuntimeOverrides, RuntimeSettings, build_runtime
from llm_materials.workflow.approval import ApprovalError, content_hash
from llm_materials.workflow.artifacts import CheckOutcome, ResearchArtifactType
from llm_materials.workflow.events import EventType, make_event
from llm_materials.workflow.research_authorization import (
    ResearchAuthorization,
    ResearchAuthorizationService,
    ResearchExecutionContext,
    ResearchStageRule,
    SubmissionScopeEvidence,
)


def event(workflow, kind, payload=None):
    state = workflow.status("study")
    workflow.event_store.append(
        make_event(
            "study",
            state.revision + 1,
            kind,
            "test",
            payload or {},
            previous_hash=state.last_event_hash,
        ),
        expected_revision=state.revision,
    )


@pytest.fixture
def setup(tmp_path):
    ledger = ExecutionLedger(tmp_path / "ledger.sqlite")
    bindings = {
        key: content_hash(key)
        for key in (
            "potential_hash",
            "mapping_hash",
            "recipe_hash",
            "profile_hash",
            "model_contract_hash",
            "resource_hash",
        )
    }
    prepared = {}
    adapter = SimpleNamespace(
        profile=SimpleNamespace(
            config_hash=bindings["profile_hash"],
            remote_root="/work/study",
            batch_type=BatchType.SLURM,
        ),
        prepared=lambda attempt_id: prepared[attempt_id],
    )
    context = ResearchExecutionContext(ledger, adapter)
    backend = build_runtime(
        RuntimeSettings(data_root=tmp_path / "data"),
        overrides=RuntimeOverrides(
            research_execution_context=lambda _: context,
        ),
    )
    workflow = backend.workflow
    workflow.create_project("study", "user")
    design = workflow.artifacts.write("study", ResearchArtifactType.DESIGN, 1, {"goal": "example"})
    plan = workflow.artifacts.write("study", ResearchArtifactType.PLAN, 1, {"steps": ["a", "b"]})
    workflow.approve_design("study", design.content_hash, "user")
    workflow.approve_plan("study", plan.content_hash, "user")
    workflow.authorize_start("study", "user")
    rules = tuple(
        ResearchStageRule(
            stage_id=name,
            bindings=bindings,
            generation_rule_hash=content_hash("generator-v1"),
            fixed_parameters={"temperature": 0},
            parameter_bounds={"strain": {"minimum": 0, "maximum": 0.02}},
            source_hashes={"initial": content_hash("structure")} if name == "a" else {},
            prerequisites=() if name == "a" else ("a",),
            required_checks={"prepared-input": "v1"},
            completion_checker="scientific-quality",
            completion_checker_version="v1",
            max_tasks=2,
            execution_strategy=ExecutionStrategyRequest(max_unfinished=1),
            cost_per_task=ResourceCost(cpu_hours=2, gpu_hours=1),
        )
        for name in ("a", "b")
    )
    scope = ResearchAuthorization(
        project_id="study",
        design_version=1,
        design_hash=design.content_hash,
        plan_version=1,
        plan_hash=plan.content_hash,
        remote_root="/work/study",
        stages=rules,
        max_tasks=2,
        budget=ResourceCost(cpu_hours=4, gpu_hours=2),
    )
    service = ResearchAuthorizationService(workflow, lambda _: context)
    frozen = service.prepare(scope)
    service.decide("study", frozen.version, frozen.content_hash, "user")
    return SimpleNamespace(
        workflow=workflow,
        backend=backend,
        ledger=ledger,
        bindings=bindings,
        prepared=prepared,
        service=service,
        scope=scope,
        frozen=frozen,
    )


def candidate(s, name="a", sources=None):
    task = ExecutionTask(
        task_id=f"task-{name}",
        run_id="study",
        execution_profile_id="site",
        execution_profile_hash=s.bindings["profile_hash"],
        command="lmp -in input",
        work_path=f"runs/{name}",
        forward_files=["input"],
        backward_files=["output"],
        expected_outputs=["output"],
        input_hash=content_hash(f"input-{name}"),
        approval_hash=content_hash("preparation"),
        dependencies=[],
    )
    s.ledger.register_task(task)
    attempt = ExecutionAttempt(
        attempt_id=f"attempt-{name}",
        task_id=task.task_id,
        submission_hash="a" * 40,
        job_hash="b" * 40,
        scheduler_job_id=None,
        cluster_id="site",
        raw_state="unsubmitted",
        normalized_state=NormalizedExecutionState.UNSUBMITTED,
        retry_index=0,
        reserved_budget=ResourceUsage(cpu_hours=2, gpu_hours=1),
        used_budget=ResourceUsage(),
    )
    s.ledger.record_attempt(attempt)
    s.prepared[attempt.attempt_id] = SimpleNamespace(
        binding=SimpleNamespace(
            task_hash=execution_task_hash(task),
            resources_hash=s.bindings["resource_hash"],
            input_hash=task.input_hash,
            profile_hash=s.bindings["profile_hash"],
        )
    )
    manifest = s.workflow.artifacts.write_next(
        "study",
        ResearchArtifactType.SUBMISSION,
        {
            "stage": name,
            "bindings": s.bindings,
            "tasks": [task.model_dump(mode="json")],
            "attempts": [{"task_id": task.task_id, "attempt_id": attempt.attempt_id}],
            "execution_strategy": {
                "mode": "sliding_window",
                "max_unfinished": 1,
                "max_running": None,
            },
        },
    )
    evidence = SubmissionScopeEvidence(
        manifest_version=manifest.version,
        manifest_hash=manifest.content_hash,
        stage_id=name,
        bindings=s.bindings,
        generation_rule_hash=content_hash("generator-v1"),
        parameters={"temperature": 0, "strain": 0.01},
        input_hashes={task.task_id: task.input_hash},
        work_directories={task.task_id: f"/work/study/{task.work_path}"},
        source_hashes=sources or {"initial": content_hash("structure")},
        check_ids=("0" * 64,),
    )
    return with_check(s, evidence)


def with_check(s, evidence):
    receipt = s.workflow.artifacts.run_check_once(
        "study",
        "prepared-input",
        checker_version="v1",
        dependency_hashes={
            "manifest": evidence.manifest_hash,
            "scope": s.frozen.content_hash,
            "facts": evidence.facts_hash(),
            "generation_rule": evidence.generation_rule_hash,
        },
        checker=lambda: CheckOutcome(status="passed"),
    )
    return evidence.model_copy(update={"check_ids": (receipt.check_id,)})


def pending(s, evidence, first=True):
    if first:
        event(s.workflow, EventType.PREPARATION_STARTED)
    else:
        s.workflow.begin_next_submission_stage("study", "test")
    event(
        s.workflow,
        EventType.SUBMISSION_PACKAGE_READY,
        {
            "pending_approval": {
                "artifact_type": "submission",
                "artifact_version": evidence.manifest_version,
                "artifact_hash": evidence.manifest_hash,
            }
        },
    )


def test_runtime_derives_exact_approval_and_does_not_reserve_twice(setup):
    s = setup
    evidence = candidate(s)
    s.service.bind_submission("study", evidence)
    pending(s, evidence)
    response = CodexBridge(s.backend).handle(
        CodexRequest(
            request_id="continue",
            intent=UserIntent(kind=IntentKind.RUN_UNTIL_PAUSE, project_id="study"),
        )
    )
    assert response.ok and response.result["phase"] == "ready_to_submit"
    assert response.result["submission_approval"]["artifact_hash"] == evidence.manifest_hash
    assert s.service.authorize_pending("study") is None
    assert len(s.service._usages("study", s.frozen.content_hash)) == 1


@pytest.mark.parametrize(
    "change,match",
    [
        ({"parameters": {"temperature": 0, "strain": 0.1}}, "outside approved range"),
        ({"parameters": {"temperature": False, "strain": 0.01}}, "fixed parameter"),
        ({"work_directories": {"task-a": "/work/elsewhere/a"}}, "remote root"),
        ({"work_directories": {"task-a": "/work/study/wrong"}}, "actual prepared task"),
        ({"input_hashes": {"task-a": "f" * 64}}, "actual input hashes"),
        ({"generation_rule_hash": "f" * 64}, "generation rule"),
        ({"check_ids": ("f" * 64,)}, "missing"),
    ],
)
def test_changed_scope_facts_fail_even_with_new_check(setup, change, match):
    s = setup
    evidence = candidate(s).model_copy(update=change)
    if "check_ids" not in change:
        evidence = with_check(s, evidence)
    with pytest.raises(ApprovalError, match=match):
        s.service.bind_submission("study", evidence)


def test_revoke_and_changed_plan_remove_automatic_authority(setup):
    s = setup
    evidence = candidate(s)
    s.service.bind_submission("study", evidence)
    pending(s, evidence)
    s.service.decide("study", s.frozen.version, s.frozen.content_hash, "user", revoke=True)
    assert s.service.authorize_pending("study") is None
    assert not s.service._usages("study", s.frozen.content_hash)


def finish(s, evidence):
    s.service.bind_submission("study", evidence)
    pending(s, evidence)
    s.service.authorize_pending("study")
    event(s.workflow, EventType.EXECUTION_STARTED)
    event(s.workflow, EventType.EXECUTION_COMPLETED)
    s.ledger.append_state("attempt-a", "finished")
    outputs = {"relaxed": content_hash("accepted-reference")}
    receipt = s.workflow.artifacts.run_check_once(
        "study",
        "scientific-quality",
        checker_version="v1",
        dependency_hashes={
            "scope": s.frozen.content_hash,
            "manifest": evidence.manifest_hash,
            "outputs": content_hash(outputs),
        },
        checker=lambda: CheckOutcome(status="passed"),
    )
    s.service.record_completion("study", evidence.manifest_hash, outputs, receipt.check_id)
    return outputs


def test_second_stage_uses_accepted_output_and_cumulative_budget(setup):
    s = setup
    first = candidate(s)
    outputs = finish(s, first)
    second = candidate(s, "b", outputs)
    s.service.bind_submission("study", second)
    pending(s, second, first=False)
    approval = s.service.authorize_pending("study")
    assert approval.artifact_hash == second.manifest_hash
    assert (
        sum(
            item.content["task_count"] for item in s.service._usages("study", s.frozen.content_hash)
        )
        == 2
    )


def test_failed_real_attempt_blocks_completion_even_if_check_says_pass(setup):
    s = setup
    evidence = candidate(s)
    s.service.bind_submission("study", evidence)
    pending(s, evidence)
    s.service.authorize_pending("study")
    outputs = {"relaxed": content_hash("bad")}
    receipt = s.workflow.artifacts.run_check_once(
        "study",
        "scientific-quality",
        checker_version="v1",
        dependency_hashes={
            "scope": s.frozen.content_hash,
            "manifest": evidence.manifest_hash,
            "outputs": content_hash(outputs),
        },
        checker=lambda: CheckOutcome(status="passed"),
    )
    with pytest.raises(ApprovalError, match="successful real execution"):
        s.service.record_completion("study", evidence.manifest_hash, outputs, receipt.check_id)


def test_budget_exhaustion_does_not_approve(setup):
    s = setup
    scope = s.scope.model_copy(update={"budget": ResourceCost(cpu_hours=1)})
    s.frozen = s.service.prepare(scope)
    s.service.decide("study", s.frozen.version, s.frozen.content_hash, "user")
    evidence = candidate(s)
    s.service.bind_submission("study", evidence)
    pending(s, evidence)
    with pytest.raises(ApprovalError, match="budget exceeded"):
        s.service.authorize_pending("study")
    assert not s.service._usages("study", s.frozen.content_hash)


def test_nonfinite_scope_is_rejected(setup):
    raw = setup.scope.model_dump(mode="json")
    raw["budget"]["cpu_hours"] = float("inf")
    with pytest.raises(ValueError, match="finite"):
        ResearchAuthorization.model_validate(raw)


def test_revocation_removes_not_yet_executed_derived_approval(setup):
    from llm_materials.contracts.execution import ApprovalStage
    from llm_materials.workflow.states import WorkflowPhase

    s = setup
    evidence = candidate(s)
    s.service.bind_submission("study", evidence)
    pending(s, evidence)
    s.service.authorize_pending("study")
    s.service.decide("study", s.frozen.version, s.frozen.content_hash, "user", revoke=True)
    assert s.workflow.current_approval("study", ApprovalStage.SUBMISSION) is None
    assert s.workflow.status("study").phase is WorkflowPhase.SUBMISSION_REVIEW


def test_restart_after_budget_reservation_recovers_same_manifest(setup, monkeypatch):
    s = setup
    evidence = candidate(s)
    s.service.bind_submission("study", evidence)
    pending(s, evidence)
    original = s.workflow.approve_submission
    monkeypatch.setattr(
        s.workflow,
        "approve_submission",
        lambda *a: (_ for _ in ()).throw(RuntimeError("interrupted")),
    )
    with pytest.raises(RuntimeError, match="interrupted"):
        s.service.authorize_pending("study")
    monkeypatch.setattr(s.workflow, "approve_submission", original)
    assert s.service.authorize_pending("study").artifact_hash == evidence.manifest_hash
    assert len(s.service._usages("study", s.frozen.content_hash)) == 1


def test_unknown_state_after_acceptance_blocks_next_stage(setup):
    s = setup
    outputs = finish(s, candidate(s))
    evidence = candidate(s, "b", outputs)
    s.service.bind_submission("study", evidence)
    pending(s, evidence, first=False)
    s.ledger.append_state("attempt-a", "unknown")
    with pytest.raises(ApprovalError, match="failed, pending or unknown"):
        s.service.authorize_pending("study")


def test_real_runtime_uses_approved_strategy_and_worker_without_resubmission(setup, monkeypatch):
    s = setup
    evidence = candidate(s)
    s.service.bind_submission("study", evidence)
    pending(s, evidence)
    s.service.authorize_pending("study")
    calls = []

    class Backend:
        def __init__(self, adapter):
            pass

        def submit(self, attempt):
            calls.append(attempt.attempt_id)
            return BackendObservation("123", "running")

        def reconcile(self, attempt):
            return BackendObservation("123", "finished")

    monkeypatch.setattr(
        "llm_materials.workflow.execution_runtime.DPDispatcherExecutionBackend", Backend
    )
    intent = UserIntent(kind=IntentKind.RUN_UNTIL_PAUSE, project_id="study")
    first = s.backend.execute(intent)
    assert first["execution_status"]["active_count"] == 1
    second = s.backend.execute(intent)
    assert second["execution_status"]["scheduler_success_count"] == 1
    assert second["execution_status"]["output_complete_count"] == 0
    assert calls == ["attempt-a"]

    context = s.service.execution_context("study")
    context.adapter.workspace_root = s.workflow.event_store.layout.root / "staging"
    context.adapter.workspace_root.mkdir()
    downloads = []

    def download(subset):
        downloads.append(subset.belonging_tasks)
        work = context.adapter.workspace_root / "runs/a"
        work.mkdir(parents=True, exist_ok=True)
        (work / "output").write_text("computed result", encoding="utf-8")

    prepared = s.prepared["attempt-a"]
    prepared.task = SimpleNamespace(task_work_path="runs/a")
    prepared.submission = SimpleNamespace(belonging_tasks=[prepared.task])
    prepared.machine = SimpleNamespace(context=SimpleNamespace(download=download))
    collect = UserIntent(kind=IntentKind.COLLECT_EXECUTION_OUTPUTS, project_id="study")
    collected = s.backend.execute(collect)
    assert collected["execution_status"]["output_complete_count"] == 1
    assert collected["scientific_status"] == "awaiting_review"
    s.backend.execute(collect)
    assert len(downloads) == 1


def test_default_execution_context_reuses_existing_ssh_registry(setup, tmp_path):
    import json

    from llm_materials.execution.dispatcher import RemoteRootRegistry
    from llm_materials.execution.models import ExecutionProfile, profile_config_hash

    s = setup
    workspace = tmp_path / "work"
    workspace.mkdir()
    data = {
        "profile_id": "ssh-site",
        "cluster_id": "cluster",
        "batch_type": "Slurm",
        "context_type": "SSHContext",
        "local_root": "/staging/study",
        "remote_root": "/work/study",
        "approved_remote_root": "/work/study",
        "queue_allowlist": ["gpu"],
        "backend_options": {"hostname": "example.test", "port": 22},
        "credential_ref": "secret://cluster",
    }
    profile = ExecutionProfile.model_validate({**data, "config_hash": profile_config_hash(data)})
    profile_file = tmp_path / "profile.json"
    profile_file.write_text(profile.model_dump_json(), encoding="utf-8")
    registry = RemoteRootRegistry(tmp_path / "registry")
    registry.claim("study", profile)
    (s.workflow.event_store.layout.project_dir("study") / "execution-context.json").write_text(
        json.dumps(
            {
                "workspace_root": str(workspace),
                "ledger_path": str(s.ledger.path),
                "profile_path": str(profile_file),
                "root_registry_path": str(registry.state_root),
            }
        ),
        encoding="utf-8",
    )
    service = ResearchAuthorizationService(s.workflow)
    actual = service.execution_context("study")
    assert actual.adapter.profile.config_hash == profile.config_hash
    actual.adapter.root_registry.require_claim("study", profile)
