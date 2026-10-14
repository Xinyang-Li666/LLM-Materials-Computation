from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from llm_materials.contracts.execution import ApprovalStage
from llm_materials.execution.dispatcher import execution_input_hash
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
from llm_materials.runtime import RuntimeOverrides, RuntimeSettings, build_runtime
from llm_materials.workflow.artifacts import ResearchArtifactType
from llm_materials.workflow.execution_runtime import ApprovedExecutionRuntime
from llm_materials.workflow.prepared_package import (
    PACKAGE_FILENAME,
    freeze_prepared_execution_package,
    prepared_package_hash,
)
from llm_materials.workflow.research_authorization import ResearchAuthorizationService


@pytest.mark.parametrize("failed", [False, True])
@pytest.mark.parametrize("asset_status", ["unchanged", "changed", "unavailable"])
def test_first_use_environment_probe_uses_submission_approval_and_worker(
    tmp_path, monkeypatch, failed, asset_status
):
    from llm_materials.validation.capabilities import LammpsRuntimeProfile

    from tests.contract.dpdispatcher.test_prepare import container_profile
    from tests.unit.execution.test_worker import FakeBackend
    from tests.unit.validation.test_preflight import (
        POTENTIAL,
        SETUP,
        SUCCESS_DUMP,
        SUCCESS_LOG,
        model_binding,
        request,
        sha,
    )

    profile_data = {
        "profile_id": "site-a",
        "cluster_id": "cluster-a",
        "batch_type": "Slurm",
        "context_type": "LocalContext",
        "local_root": "/tmp/local",
        "remote_root": "/tmp/remote",
        "queue_allowlist": ["ty_normal"],
        "backend_options": {"retry_count": 0},
        "credential_ref": None,
        "lammps_executable": "lmp_mpi",
        "container_launcher": container_profile().container_launcher.model_dump(mode="json"),
    }
    profile = ExecutionProfile.model_validate(
        {**profile_data, "config_hash": profile_config_hash(profile_data)}
    )
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "runs" / "probe").mkdir(parents=True)
    (workspace / "runs" / "probe" / "structure.data").write_text("data\n", encoding="utf-8")
    model_path = workspace / "runs" / "model.pb"
    model_path.write_bytes(b"test-model")

    class Adapter:
        def __init__(self):
            self.workspace_root = workspace
            self.profile = profile
            self.prepared_count = 0

        def authorize(self, **_kwargs):
            return None

        def check_environment_assets(self, observed, **_options):
            assert observed.container_image_digest == "c" * 64
            return {"status": asset_status}

        def prepare(self, task, _resources):
            self.prepared_count += 1
            self.task = task
            return ExecutionAttempt(
                attempt_id=f"attempt-{task.task_id}",
                task_id=task.task_id,
                submission_hash="a" * 40,
                job_hash="b" * 40,
                scheduler_job_id=None,
                cluster_id=profile.cluster_id,
                raw_state="unsubmitted",
                normalized_state=NormalizedExecutionState.UNSUBMITTED,
                retry_index=0,
                reserved_budget=ResourceUsage(cpu_hours=1),
                used_budget=ResourceUsage(),
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            )

        def validate_prepared(self, _attempt_id):
            return None

        def prepared(self, attempt_id):
            task = context.ledger.get_task(context.ledger.get_attempt(attempt_id).task_id)

            class DownloadContext:
                def download(self, _submission, **options):
                    if failed:
                        assert options == {"check_exists": True, "mark_failure": False}
                    task_root = workspace / task.work_path
                    task_root.mkdir(parents=True, exist_ok=True)
                    runtime = LammpsRuntimeProfile.create(
                        execution_profile_id=profile.profile_id,
                        execution_profile_hash=profile.config_hash,
                        command_argv=("lmp_mpi",),
                        lammps_version="LAMMPS test build",
                        deepmd_version="DeepMD test build",
                        executable_hash="a" * 64,
                        capabilities=(
                            "lammps:pair_style/deepmd",
                            "lammps:compute/centroid-stress-atom",
                        ),
                        node_class="test-node-family",
                        accelerator_class="test-DCU",
                        runtime_libraries_hash="b" * 64,
                        container_image_digest="c" * 64,
                        launcher_environment_hash="d" * 64,
                    )
                    log = SUCCESS_LOG.replace(
                        "Loop time of 0.01 on 1 procs for 0 steps with 2 atoms",
                        "10 2 500 -20 -20 100 100 100 100 0 0 0\n"
                        "Loop time of 0.01 on 1 procs for 10 steps with 2 atoms",
                    )
                    dump = SUCCESS_DUMP + SUCCESS_DUMP.replace(
                        "0\nITEM: NUMBER OF ATOMS", "10\nITEM: NUMBER OF ATOMS", 1
                    )
                    values = {
                        "log.lammps": log,
                        "preflight.dump": dump,
                        "stdout.log": "DeePMD-kit loaded model; completed\n",
                        "stderr.log": "",
                        "runtime-observation.json": json.dumps(
                            runtime.model_dump(mode="json", exclude={"content_hash"}),
                            sort_keys=True,
                            separators=(",", ":"),
                        ),
                        "preflight.exit-code": "0\n",
                    }
                    for name, content in values.items():
                        if failed and name != "stderr.log":
                            continue
                        (task_root / name).write_text(content, encoding="utf-8")

            return SimpleNamespace(
                binding=SimpleNamespace(
                    input_hash=task.input_hash,
                    profile_hash=profile.config_hash,
                ),
                task=task,
                submission=SimpleNamespace(belonging_tasks=[task]),
                machine=SimpleNamespace(context=DownloadContext()),
            )

    adapter = Adapter()
    context = type(
        "Context",
        (),
        {"adapter": adapter, "ledger": ExecutionLedger(tmp_path / "ledger.sqlite")},
    )()
    backend = build_runtime(
        RuntimeSettings(data_root=tmp_path / "data"),
        overrides=RuntimeOverrides(research_execution_context=lambda _project: context),
    )
    workflow = backend.workflow
    workflow.create_project("environment-study", "user")
    design = workflow.artifacts.write_next(
        "environment-study",
        ResearchArtifactType.DESIGN,
        {"execution_route": "prepared_package", "campaign_kind": "general_md"},
    )
    workflow.approve_design("environment-study", design.content_hash, "user")
    resources = ResourceRequest(
        nodes=1,
        cpu_per_node=8,
        gpu_per_node=1,
        memory_gb=16,
        walltime_minutes=10,
        queue="ty_normal",
        group_size=1,
        parallel_degree=1,
        environment_modules=[],
        source_files=[],
        environment_values={},
    )
    probe_request = request(
        model_binding(sha(b"test-model")),
        input_id="node-probe",
        run_id="environment-study",
        work_path="runs/probe",
        runtime_profile=None,
        declared_command_argv=("lmp_mpi",),
        kind="short_integration",
        short_steps=10,
        temperature_K=500,
        velocity_seed=20261009,
        timestep_ps=0.0005,
    )
    strategy = ExecutionStrategyRequest(mode="sliding_window", max_unfinished=1)
    downstream_root = workspace / "runs" / "downstream"
    downstream_root.mkdir(parents=True)
    (downstream_root / "run.sh").write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
    downstream_task = ExecutionTask(
        task_id="downstream-task",
        run_id="environment-study",
        execution_profile_id=profile.profile_id,
        execution_profile_hash=profile.config_hash,
        command="bash run.sh",
        work_path="runs/downstream",
        forward_files=["run.sh"],
        backward_files=["result.out"],
        expected_outputs=["result.out"],
        input_hash=execution_input_hash(downstream_root, ["run.sh"]),
        approval_hash="0" * 64,
        dependencies=[],
    )
    raw = {
        "tasks": [downstream_task.model_dump(mode="json")],
        "resources": resources.model_dump(mode="json"),
        "execution_strategy": strategy.model_dump(mode="json"),
        "environment_preflight": {
            "request": probe_request.model_dump(mode="json"),
            "setup_input": SETUP,
            "potential_mod": POTENTIAL,
            "model_path": str(model_path),
        },
    }
    package_hash = prepared_package_hash(raw)
    plan = workflow.artifacts.write_next(
        "environment-study",
        ResearchArtifactType.PLAN,
        {"prepared_execution_package_hash": package_hash},
    )
    workflow.approve_plan("environment-study", plan.content_hash, "user")
    workflow.authorize_start("environment-study", "user")
    raw["tasks"][0]["approval_hash"] = plan.content_hash
    package_path = workflow.event_store.layout.project_dir("environment-study") / PACKAGE_FILENAME
    package_path.write_text(json.dumps(raw), encoding="utf-8")
    scopes = ResearchAuthorizationService(workflow, lambda _project: context)

    prepared = freeze_prepared_execution_package(
        workflow,
        workflow.artifacts,
        workflow.event_store.layout,
        "environment-study",
        scopes=scopes,
    )

    assert prepared["campaign_kind"] == "md_environment_preflight"
    assert prepared["submitted_count"] == 0
    assert adapter.prepared_count == 1
    assert workflow.current_approval("environment-study", ApprovalStage.SUBMISSION) is None

    class CompletingBackend(FakeBackend):
        def reconcile_intent(self, _attempt, _intent):
            return None

        def reconcile(self, attempt):
            self.reconcile_count += 1
            return SimpleNamespace(
                scheduler_job_id=attempt.scheduler_job_id,
                raw_state="terminated" if failed else "finished",
            )

        def download_outputs(self, attempt_id):
            adapter.prepared(attempt_id).machine.context.download(None)

    fake = CompletingBackend()
    monkeypatch.setattr(
        "llm_materials.workflow.execution_runtime.DPDispatcherExecutionBackend",
        lambda _adapter: fake,
    )
    workflow.approve_submission(
        "environment-study", prepared["manifest_version"], prepared["manifest_hash"], "user"
    )
    execution = ApprovedExecutionRuntime(workflow, scopes)
    execution.run_cycle("environment-study")
    result = execution.run_cycle("environment-study")
    assert result is not None
    assert fake.submit_count == 1, result
    execution.run_cycle("environment-study")
    collected = execution.run_cycle("environment-study", collect_outputs=True)
    assert collected is not None
    assert fake.submit_count == 1
    if failed:
        archive = workflow.artifacts.read(
            "environment-study", ResearchArtifactType.EXECUTION_COLLECTION, 1
        )
        assert archive.content["diagnostics_only"] is True
        assert "preflight.dump" in archive.content["missing_files"]
        assert collected["environment_finalization"][0]["status"] == "evidence_incomplete"
        execution.run_cycle("environment-study", collect_outputs=True)
        assert fake.submit_count == 1
        return
    from llm_materials.execution.environment_cache import declared_md_environment_key

    source = workflow.artifacts.read_environment_check_for_declared_source(
        declared_md_environment_key(profile, resources)
    )
    assert source is not None
    assert source[1].status == "passed", source[1].failure_codes
    # Re-evaluate archived evidence through the public entry, without downloading or submitting.
    reviewed = []
    monkeypatch.setattr(
        "llm_materials.workflow.environment_preflight.finalize_md_environment_preflight",
        lambda **kwargs: (reviewed.append(kwargs), source[1]),
    )
    execution.run_cycle("environment-study", collect_outputs=True, reviewed_diagnostic_rules=())
    assert len(reviewed) == 1
    assert reviewed[0]["scheduler_succeeded"] is True
    assert fake.submit_count == 1
    prepared_after_probe = freeze_prepared_execution_package(
        workflow,
        workflow.artifacts,
        workflow.event_store.layout,
        "environment-study",
        scopes=scopes,
    )
    if asset_status != "unchanged":
        assert prepared_after_probe["pause_code"] == "MD_ENVIRONMENT_ASSETS_" + asset_status.upper()
        assert adapter.prepared_count == 1
        assert fake.submit_count == 1
        return
    assert prepared_after_probe["campaign_kind"] == "prepared_execution_package"
    assert prepared_after_probe["phase"] == "submission_review"
    assert prepared_after_probe["pause_code"] == "APPROVAL_REQUIRED"
    assert adapter.prepared_count == 2
    assert fake.submit_count == 1
    submission_versions = workflow.artifacts.next_version(
        "environment-study", ResearchArtifactType.SUBMISSION
    )
    repeated = freeze_prepared_execution_package(
        workflow,
        workflow.artifacts,
        workflow.event_store.layout,
        "environment-study",
        scopes=scopes,
    )
    assert repeated == prepared_after_probe
    assert (
        workflow.artifacts.next_version("environment-study", ResearchArtifactType.SUBMISSION)
        == submission_versions
    )
    assert adapter.prepared_count == 2
    assert fake.submit_count == 1
