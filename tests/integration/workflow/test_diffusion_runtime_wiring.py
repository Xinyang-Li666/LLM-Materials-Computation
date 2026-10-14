"""Official runtime routing and frozen-stage authorization boundaries."""

from pathlib import Path

import pytest
from llm_materials.codex_bridge import CodexBridge, CodexRequest, IntentKind, UserIntent
from llm_materials.runtime import RuntimeSettings, build_runtime
from llm_materials.workflow.artifacts import ResearchArtifactType
from llm_materials.workflow.diffusion_freeze import freeze_prepared_diffusion_stage
from llm_materials.workflow.orchestration import CapabilityUnavailable


def ready_project(tmp_path: Path, kind="atomic_self_diffusion", start=True):
    backend = build_runtime(RuntimeSettings(data_root=tmp_path))
    workflow = backend.workflow
    workflow.create_project("study", "user")
    design = workflow.artifacts.write_next(
        "study", ResearchArtifactType.DESIGN, {"campaign_kind": kind}
    )
    workflow.approve_design("study", design.content_hash, "user")
    plan = workflow.artifacts.write_next(
        "study", ResearchArtifactType.PLAN, {"steps": ["preflight"]}
    )
    workflow.approve_plan("study", plan.content_hash, "user")
    if start:
        workflow.authorize_start("study", "user")
    return backend


def test_diffusion_missing_snapshot_reports_specific_capability(tmp_path):
    backend = ready_project(tmp_path)
    with pytest.raises(CapabilityUnavailable, match="DIFFUSION_PREPARATION_SNAPSHOT_REQUIRED"):
        freeze_prepared_diffusion_stage(
            backend.workflow,
            backend.workflow.artifacts,
            backend.workflow.event_store.layout,
            "study",
        )


def test_diffusion_does_not_reuse_elastic_design(tmp_path):
    backend = ready_project(tmp_path, kind="elastic")
    assert (
        freeze_prepared_diffusion_stage(
            backend.workflow,
            backend.workflow.artifacts,
            backend.workflow.event_store.layout,
            "study",
        )
        is None
    )


def test_start_gate_checked_before_any_preparation(tmp_path):
    backend = ready_project(tmp_path, start=False)
    with pytest.raises(ValueError, match="start"):
        freeze_prepared_diffusion_stage(
            backend.workflow,
            backend.workflow.artifacts,
            backend.workflow.event_store.layout,
            "study",
        )


def test_official_bridge_routes_diffusion_explicitly(tmp_path):
    backend = ready_project(tmp_path)
    result = CodexBridge(backend).handle(
        CodexRequest(
            request_id="resume",
            intent=UserIntent(kind=IntentKind.RUN_UNTIL_PAUSE, project_id="study"),
        )
    )
    assert "DIFFUSION_PREPARATION_SNAPSHOT_REQUIRED" in str(result)


def test_official_bridge_resumes_interrupted_preparation(tmp_path):
    from llm_materials.workflow.events import EventType, make_event

    backend = ready_project(tmp_path)
    state = backend.workflow.status("study")
    backend.workflow.event_store.append(
        make_event(
            "study",
            state.revision + 1,
            EventType.PREPARATION_STARTED,
            "test",
            {},
            previous_hash=state.last_event_hash,
        ),
        expected_revision=state.revision,
    )
    result = CodexBridge(backend).handle(
        CodexRequest(
            request_id="resume",
            intent=UserIntent(kind=IntentKind.RUN_UNTIL_PAUSE, project_id="study"),
        )
    )
    assert "DIFFUSION_PREPARATION_SNAPSHOT_REQUIRED" in str(result)


def test_persisted_checks_bind_actual_inputs_not_only_pass_flag(tmp_path):
    from types import SimpleNamespace

    from llm_materials.workflow.artifacts import CheckOutcome
    from llm_materials.workflow.diffusion_freeze import _require_checks

    backend = ready_project(tmp_path)
    store = backend.workflow.artifacts
    dependencies = {
        "preparation": "a" * 64,
        "profile": "b" * 64,
        "model": "c" * 64,
        "resources": "d" * 64,
    }
    receipt = store.run_check_once(
        "study",
        "diffusion-static-input",
        dependency_hashes={**dependencies, "input": "e" * 64},
        checker_version="v1",
        checker=lambda: CheckOutcome(status="passed"),
    )
    root = backend.workflow.event_store.layout.project_dir("study")
    tasks = [SimpleNamespace(input_hash="e" * 64)]
    assert _require_checks(root, [receipt.check_id], dependencies, tasks, require_node=False)
    with pytest.raises(CapabilityUnavailable, match="INPUT_CHECKS"):
        _require_checks(
            root,
            [receipt.check_id],
            dependencies,
            [SimpleNamespace(input_hash="f" * 64)],
            require_node=False,
        )
    with pytest.raises(CapabilityUnavailable, match="NODE_PREFLIGHT"):
        _require_checks(root, [receipt.check_id], dependencies, tasks, require_node=True)
    import json

    path = next((root / "artifacts" / "checks" / receipt.check_id[:24]).glob("v*.json"))
    changed = json.loads(path.read_text(encoding="utf-8"))
    changed["checker_version"] = "tampered"
    path.write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(ValueError, match="identity"):
        _require_checks(root, [receipt.check_id], dependencies, tasks, require_node=False)


def test_real_dispatcher_prepares_exact_preflight_and_reuses_attempt(tmp_path, monkeypatch):
    import json

    from llm_materials.execution.dispatcher import DPDispatcherAdapter, execution_resources_hash
    from llm_materials.execution.ledger import ExecutionLedger
    from llm_materials.execution.models import ExecutionTask, ResourceRequest
    from llm_materials.runtime import RuntimeOverrides
    from llm_materials.workflow.artifacts import CheckOutcome
    from llm_materials.workflow.diffusion_freeze import diffusion_configuration_hash
    from llm_materials.workflow.diffusion_models import DiffusionPreparationSnapshot
    from llm_materials.workflow.diffusion_steps import DiffusionPreparationSteps
    from llm_materials.workflow.research_authorization import (
        ResearchAuthorizationService,
        ResearchExecutionContext,
    )

    from tests.contract.dpdispatcher.test_prepare import profile
    from tests.unit.workflow.test_diffusion_preparation_steps import (
        _prepared_snapshot,
        _request,
        _write,
    )

    root = tmp_path / "workspace"
    root.mkdir()
    snapshot, sources = _prepared_snapshot(root)
    snapshot["collection_mode"] = "control_transfer"
    adapter = DPDispatcherAdapter(root, profile())
    context = ResearchExecutionContext(ExecutionLedger(tmp_path / "execution.sqlite"), adapter)
    backend = build_runtime(
        RuntimeSettings(data_root=tmp_path / "data"),
        overrides=RuntimeOverrides(research_execution_context=lambda _: context),
    )
    workflow = backend.workflow
    workflow.create_project("p1", "user")
    design = workflow.artifacts.write_next(
        "p1", ResearchArtifactType.DESIGN, {"campaign_kind": "atomic_self_diffusion"}
    )
    workflow.approve_design("p1", design.content_hash, "user")
    snapshot["design_hash"] = design.content_hash
    snapshot["profile_hash"] = adapter.profile.config_hash
    task = ExecutionTask(
        task_id="preflight-one",
        run_id="p1",
        execution_profile_id=adapter.profile.profile_id,
        execution_profile_hash=adapter.profile.config_hash,
        command="lmp -in probe.in",
        work_path="diffusion/preflight-one",
        forward_files=["probe.in"],
        backward_files=["log.lammps"],
        expected_outputs=["log.lammps"],
        input_hash="e" * 64,
        approval_hash=design.content_hash,
        dependencies=[],
    )
    work = root / task.work_path
    probe_hash = _write(work / "probe.in", b"run 0\n")
    from llm_materials.execution.dispatcher import execution_input_hash

    task = task.model_copy(update={"input_hash": execution_input_hash(work, task.forward_files)})
    short = snapshot["short_test_package"]
    short["task_hash"] = _write(root / "sources/short-task.json", task.model_dump_json().encode())
    short["checker_hash"] = _write(root / "sources/short-checker.json", b'{"checker":"existing"}')
    short["source_hashes"] = {"probe.in": probe_hash}
    sources.update(
        {
            short["task_ref"]: "sources/short-task.json",
            short["checker_ref"]: "sources/short-checker.json",
            "probe.in": f"{task.work_path}/probe.in",
        }
    )
    frozen = DiffusionPreparationSnapshot.model_validate(snapshot)
    plan = workflow.artifacts.write_next(
        "p1",
        ResearchArtifactType.PLAN,
        {"diffusion_configuration_hash": diffusion_configuration_hash(frozen)},
    )
    workflow.approve_plan("p1", plan.content_hash, "user")
    workflow.authorize_start("p1", "user")
    snapshot["plan_hash"] = plan.content_hash
    request = _request(
        root,
        snapshot,
        sources,
        stage="preflight",
        run_id="p1",
        profile_id=adapter.profile.profile_id,
        approval_hash=plan.content_hash,
    )
    prepared = DiffusionPreparationSteps().prepare(request)
    assert prepared.status.value == "completed", prepared
    tasks = [ExecutionTask.model_validate(item) for item in prepared.payload["execution_tasks"]]
    resources = ResourceRequest.model_validate(short["resources"])
    check = workflow.artifacts.run_check_once(
        "p1",
        "diffusion-static-input",
        checker_version="test-v1",
        dependency_hashes={
            "preparation": prepared.payload["preparation_hash"],
            "profile": adapter.profile.config_hash,
            "model": snapshot["model_binding"]["model_hash"],
            "resources": execution_resources_hash(resources),
            "input": tasks[0].input_hash,
        },
        checker=lambda: CheckOutcome(status="passed"),
    )
    directory = workflow.event_store.layout.project_dir("p1")
    (directory / "diffusion-preparation.json").write_text(
        json.dumps({"request": request.model_dump(mode="json"), "check_ids": [check.check_id]}),
        encoding="utf-8",
    )
    scopes = ResearchAuthorizationService(workflow, lambda _: context)
    result = freeze_prepared_diffusion_stage(
        workflow, workflow.artifacts, workflow.event_store.layout, "p1", scopes=scopes
    )
    assert result["submitted_count"] == 0
    assert result["phase"] == "submission_review"
    restored = freeze_prepared_diffusion_stage(
        workflow, workflow.artifacts, workflow.event_store.layout, "p1", scopes=scopes
    )
    assert result == restored
    attempts = context.ledger.attempts_for_task(tasks[0].task_id)
    assert len(attempts) == 1
    assert attempts[0].scheduler_job_id is None
    from llm_materials.workflow.execution_runtime import ApprovedExecutionRuntime

    from tests.unit.execution.test_worker import FakeBackend

    fake = FakeBackend()
    monkeypatch.setattr(
        "llm_materials.workflow.execution_runtime.DPDispatcherExecutionBackend", lambda _: fake
    )
    execution = ApprovedExecutionRuntime(workflow, scopes)
    assert execution.run_cycle("p1") is None
    assert fake.submit_count == 0
    workflow.approve_submission("p1", result["manifest_version"], result["manifest_hash"], "user")
    execution.run_cycle("p1")
    assert fake.submit_count == 1
    request_data = request.model_dump(mode="json")
    request_data["inputs"]["stage"] = "production"
    (directory / "diffusion-preparation.json").write_text(
        json.dumps({"request": request_data, "check_ids": [check.check_id]}), encoding="utf-8"
    )
    with pytest.raises(CapabilityUnavailable, match="POST_PREFLIGHT_WIRING_DEFERRED"):
        freeze_prepared_diffusion_stage(
            workflow, workflow.artifacts, workflow.event_store.layout, "p1", scopes=scopes
        )
    execution.run_cycle("p1")
    assert fake.submit_count == 1


def test_explicit_prepared_package_route_rejects_unresolved_environment_evidence(tmp_path):
    import json
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from llm_materials.codex_bridge import CodexBridge, CodexRequest, IntentKind, UserIntent
    from llm_materials.execution.dispatcher import execution_input_hash
    from llm_materials.execution.environment_cache import resolve_md_environment_check
    from llm_materials.execution.ledger import ExecutionLedger
    from llm_materials.execution.models import (
        ExecutionAttempt,
        ExecutionProfile,
        ExecutionTask,
        NormalizedExecutionState,
        ResourceRequest,
        ResourceUsage,
        profile_config_hash,
    )
    from llm_materials.execution.strategy import ExecutionStrategyRequest
    from llm_materials.runtime import RuntimeOverrides
    from llm_materials.validation.capabilities import LammpsRuntimeProfile
    from llm_materials.workflow.artifacts import CheckOutcome

    profile_data = {
        "profile_id": "test-site",
        "cluster_id": "test-site",
        "batch_type": "Slurm",
        "context_type": "LocalContext",
        "local_root": "/tmp/local",
        "remote_root": "/tmp/remote",
        "queue_allowlist": ["debug"],
        "backend_options": {"retry_count": 0},
        "credential_ref": None,
    }
    profile = ExecutionProfile.model_validate(
        {**profile_data, "config_hash": profile_config_hash(profile_data)}
    )
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    class Adapter:
        def __init__(self):
            self.workspace_root = workspace
            self.profile = profile
            self.prepared_calls = 0

        def authorize(self, **_kwargs):
            pass

        def prepare(self, task, _resources):
            self.prepared_calls += 1
            now = datetime.now(UTC)
            return ExecutionAttempt(
                attempt_id=f"attempt-{task.task_id}",
                task_id=task.task_id,
                submission_hash="a" * 40,
                job_hash="b" * 40,
                scheduler_job_id=None,
                cluster_id="test-site",
                raw_state="unsubmitted",
                normalized_state=NormalizedExecutionState.UNSUBMITTED,
                retry_index=0,
                reserved_budget=ResourceUsage(),
                used_budget=ResourceUsage(),
                created_at=now,
                updated_at=now,
            )

    adapter = Adapter()
    context = SimpleNamespace(adapter=adapter, ledger=ExecutionLedger(tmp_path / "ledger.sqlite"))
    backend = build_runtime(
        RuntimeSettings(data_root=tmp_path / "data"),
        overrides=RuntimeOverrides(research_execution_context=lambda _project: context),
    )
    workflow = backend.workflow
    workflow.create_project("study", "user")
    design = workflow.artifacts.write_next(
        "study",
        ResearchArtifactType.DESIGN,
        {"campaign_kind": "atomic_self_diffusion", "execution_route": "prepared_package"},
    )
    workflow.approve_design("study", design.content_hash, "user")
    resources = ResourceRequest(
        nodes=1,
        cpu_per_node=1,
        gpu_per_node=0,
        memory_gb=1,
        walltime_minutes=5,
        queue="debug",
        group_size=1,
        parallel_degree=1,
        environment_modules=[],
        source_files=[],
        environment_values={},
    )
    tasks = []
    for task_id, material in (("al-study", "Al"), ("mg-study", "Mg")):
        work_path = f"work/{task_id}"
        work = workspace / work_path
        work.mkdir(parents=True)
        (work / "in.lammps").write_text(f"# {material}\nrun 0\n", encoding="utf-8")
        task = ExecutionTask(
            task_id=task_id,
            run_id="study",
            execution_profile_id=profile.profile_id,
            execution_profile_hash=profile.config_hash,
            command="lmp -in in.lammps",
            work_path=work_path,
            forward_files=["in.lammps"],
            backward_files=["log.lammps"],
            expected_outputs=["log.lammps"],
            input_hash=execution_input_hash(work, ["in.lammps"]),
            approval_hash="0" * 64,
            dependencies=[],
        )
        tasks.append(task)
    strategy = ExecutionStrategyRequest(mode="sliding_window", max_unfinished=1)
    runtime_profile = LammpsRuntimeProfile.create(
        execution_profile_id=profile.profile_id,
        execution_profile_hash=profile.config_hash,
        command_argv=("lmp_mpi",),
        lammps_version="test-lammps",
        deepmd_version="test-deepmd",
        executable_hash="f" * 64,
        capabilities=("lammps:pair_style/deepmd",),
        node_class="test-node",
        runtime_libraries_hash="e" * 64,
    )
    identity = resolve_md_environment_check(
        profile,
        runtime_profile,
        (),
        resources=resources,
        evidence_resolver=lambda _ref: True,
    ).identity_hash
    assert identity is not None
    check = workflow.artifacts.run_check_once(
        "study",
        "md-environment-node",
        dependency_hashes={"environment_identity": identity},
        checker_version="test-node-check-v1",
        checker=lambda: CheckOutcome(
            status="passed", evidence_refs=("node-preflight://attempt/verified",)
        ),
    )
    raw = {
        "tasks": [task.model_dump(mode="json") for task in tasks],
        "resources": resources.model_dump(mode="json"),
        "execution_strategy": strategy.model_dump(mode="json"),
        "environment_runtime_profile": runtime_profile.model_dump(mode="json"),
        "environment_check_ids": [check.check_id],
    }
    from llm_materials.workflow.prepared_package import prepared_package_hash

    package_hash = prepared_package_hash(raw)
    plan = workflow.artifacts.write_next(
        "study",
        ResearchArtifactType.PLAN,
        {"prepared_execution_package_hash": package_hash},
    )
    workflow.approve_plan("study", plan.content_hash, "user")
    workflow.authorize_start("study", "user")
    raw["tasks"] = [{**task, "approval_hash": plan.content_hash} for task in raw["tasks"]]
    package_path = (
        workflow.event_store.layout.project_dir("study") / "prepared-execution-package.json"
    )
    package_path.write_text(json.dumps(raw), encoding="utf-8")

    result = CodexBridge(backend).handle(
        CodexRequest(
            request_id="prepare-generic-package",
            intent=UserIntent(kind=IntentKind.RUN_UNTIL_PAUSE, project_id="study"),
        )
    )
    assert result.ok, result
    assert result.result["phase"] == "ready"
    assert result.result["paused"] is True
    assert result.result["pause_code"] == "MD_ENVIRONMENT_VERIFICATION_REQUIRED"
    assert "receipt_evidence_unavailable" in result.result["reason_codes"]
    assert adapter.prepared_calls == 0
