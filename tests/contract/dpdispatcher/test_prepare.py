from pathlib import Path
from types import SimpleNamespace

import pytest
from llm_materials.execution.dispatcher import (
    DPDispatcherAdapter,
    PreparationError,
    RemoteRootRegistry,
    build_transfer_manifest,
    execution_input_hash,
)
from llm_materials.execution.models import (
    BindMount,
    ContainerLauncher,
    ExecutionProfile,
    ExecutionTask,
    ResourceRequest,
    profile_config_hash,
)


def profile() -> ExecutionProfile:
    data: dict[str, object] = {
        "profile_id": "slurm-local",
        "cluster_id": "cluster-a",
        "batch_type": "Slurm",
        "context_type": "LocalContext",
        "local_root": "/srv/staging",
        "remote_root": "/scratch/jobs",
        "queue_allowlist": ["gpu"],
        "backend_options": {"retry_count": 0},
        "credential_ref": None,
    }
    data["config_hash"] = profile_config_hash(data)
    return ExecutionProfile.model_validate(data)


def ssh_profile(*, approved_remote_root: str | None = None) -> ExecutionProfile:
    data = profile().model_dump(mode="json", exclude={"config_hash"}, exclude_none=True)
    data["context_type"] = "SSHContext"
    data["credential_ref"] = "secret://cluster-a"
    data["backend_options"] = {
        "hostname": "login.cluster.example",
        "username": "researcher",
        "port": 22,
        "retry_count": 0,
    }
    if approved_remote_root is not None:
        data["approved_remote_root"] = approved_remote_root
    data["config_hash"] = profile_config_hash(data)
    return ExecutionProfile.model_validate(data)


def container_profile() -> ExecutionProfile:
    launcher = ContainerLauncher(
        environment_script="/opt/deepmd/scripts/env.sh",
        image_env_var="WHERE_IS_SIF",
        mpi_type="pmix_v3",
        runtime="singularity",
        binds=(
            BindMount(source="/opt/deepmd/case/hyhal", target="/opt/hyhal"),
            BindMount(
                source="/public/software/apprepo",
                target="/public/software/apprepo",
            ),
        ),
        container_environment_script="/opt/env.sh",
    )
    data = profile().model_dump(mode="json", exclude={"config_hash"}, exclude_none=True)
    data["credential_ref"] = None
    data["container_launcher"] = launcher.model_dump(mode="json")
    data["config_hash"] = profile_config_hash(data)
    return ExecutionProfile.model_validate(data)


def test_asset_check_reuses_existing_ssh_session_without_submission(tmp_path):
    import io
    import json

    from llm_materials.execution.models import ContextType

    calls = []
    stdout = io.BytesIO(
        json.dumps(
            {
                "status": "unchanged",
                "hashed": False,
                "cache": {"fingerprint": ["/image", 1, 2, 3, 4, 5], "digest": "a" * 64},
            }
        ).encode()
    )
    stdout.channel = SimpleNamespace(
        settimeout=lambda timeout: calls.append(("timeout", timeout)),
        recv_exit_status=lambda: 0,
    )
    session = SimpleNamespace(
        ensure_alive=lambda: calls.append("connected"),
        exec_command=lambda command: (calls.append(command), stdout, None),
    )
    adapter = DPDispatcherAdapter(
        tmp_path, container_profile().model_copy(update={"context_type": ContextType.SSH})
    )
    adapter._prepared["old-attempt"] = SimpleNamespace(
        machine=SimpleNamespace(context=SimpleNamespace(ssh_session=session))
    )
    observed = SimpleNamespace(container_image_digest="a" * 64, launcher_environment_hash="b" * 64)
    result = adapter.check_environment_assets(observed)
    assert result == {"status": "unchanged", "hashed": False}
    assert calls[0] == "connected"
    assert "source /opt/deepmd/scripts/env.sh" in calls[1]
    assert "sbatch" not in calls[1] and "srun" not in calls[1]
    assert ("timeout", 300) in calls


def resources() -> ResourceRequest:
    return ResourceRequest(
        nodes=2,
        cpu_per_node=8,
        gpu_per_node=1,
        memory_gb=32,
        walltime_minutes=90,
        queue="gpu",
        group_size=1,
        parallel_degree=1,
        environment_modules=["deepmd/3.1"],
        source_files=["/opt/env/runtime.sh"],
        environment_values={"OMP_NUM_THREADS": "8"},
    )


def task(
    root: Path,
    *,
    command: str = "lmp -in in.lammps",
    execution_profile: ExecutionProfile | None = None,
    task_id: str = "task-001",
    work_path: str = "runs/job-001",
) -> ExecutionTask:
    bound_profile = profile() if execution_profile is None else execution_profile
    work = root / work_path
    work.mkdir(parents=True)
    (work / "in.lammps").write_text("run 0\n", encoding="utf-8")
    (work / "model.pb").write_bytes(b"public-test-model")
    input_hash = execution_input_hash(work, ["in.lammps", "model.pb"])
    return ExecutionTask(
        task_id=task_id,
        run_id="run-001",
        execution_profile_id=bound_profile.profile_id,
        execution_profile_hash=bound_profile.config_hash,
        command=command,
        work_path=work_path,
        forward_files=["in.lammps", "model.pb"],
        backward_files=["log.lammps", "result.json"],
        expected_outputs=["result.json"],
        input_hash=input_hash,
        approval_hash="a" * 64,
        dependencies=[],
    )


def authorized_adapter(
    root: Path, item: ExecutionTask, request: ResourceRequest | None = None
) -> DPDispatcherAdapter:
    adapter = DPDispatcherAdapter(root, profile())
    bound_resources = resources() if request is None else request
    adapter.authorize(
        task=item,
        resources=bound_resources,
        preflight_hash="f" * 64,
    )
    return adapter


def test_readable_job_name_survives_recovery(tmp_path):
    item = task(tmp_path, task_id="melt-x008")
    adapter = authorized_adapter(tmp_path, item)
    attempt = adapter.prepare(item, resources())
    prepared = adapter.prepared(attempt.attempt_id)
    script = prepared.machine.gen_script(prepared.submission.belonging_jobs[0])
    import re

    assert re.search(r"#SBATCH --job-name=run-001-melt-x008-[a-f0-9]{8}", script)
    recovered = DPDispatcherAdapter(tmp_path, profile()).prepared(attempt.attempt_id)
    assert recovered.machine.gen_script(recovered.submission.belonging_jobs[0]) == script


@pytest.mark.parametrize("flag", ["#SBATCH --array=0-3", "#SBATCH -a 0-3%2", "#SBATCH -a0-3"])
def test_plain_submission_rejects_array_flags(tmp_path, flag):
    data = profile().model_dump(mode="json", exclude={"config_hash"}, exclude_none=True)
    data["backend_options"]["custom_flags"] = [flag]
    data["credential_ref"] = None
    data["config_hash"] = profile_config_hash(data)
    bound = ExecutionProfile.model_validate(data)
    item = task(tmp_path, execution_profile=bound)
    adapter = DPDispatcherAdapter(tmp_path, bound)
    adapter.authorize(task=item, resources=resources(), preflight_hash="f" * 64)
    with pytest.raises(PreparationError, match="array"):
        adapter.prepare(item, resources())


def test_plain_submission_rechecks_generated_script_before_submit(tmp_path):
    item = task(tmp_path)
    adapter = authorized_adapter(tmp_path, item)
    attempt = adapter.prepare(item, resources())
    prepared = adapter.prepared(attempt.attempt_id)
    prepared.submission.belonging_jobs[0].resources.custom_flags.append("#SBATCH --array=0-2")
    with pytest.raises(PreparationError, match="array"):
        adapter.validate_prepared(attempt.attempt_id)


@pytest.mark.parametrize("label", ["HTO-melt-x008", "中文 / name\n--array=0-9" * 20])
def test_custom_job_name_is_bounded_safe_and_recorded(tmp_path, label):
    import json
    import re

    data = profile().model_dump(mode="json", exclude={"config_hash"}, exclude_none=True)
    data["credential_ref"] = None
    data["backend_options"]["job_name"] = label
    data["config_hash"] = profile_config_hash(data)
    bound = ExecutionProfile.model_validate(data)
    item = task(tmp_path, execution_profile=bound)
    adapter = DPDispatcherAdapter(tmp_path, bound)
    adapter.authorize(task=item, resources=resources(), preflight_hash="f" * 64)
    attempt = adapter.prepare(item, resources())
    directory = tmp_path / "artifacts" / "execution" / attempt.attempt_id
    record = json.loads((directory / "scheduler-name.json").read_text(encoding="utf-8"))
    assert len(record["job_name"]) <= 63
    assert re.fullmatch(r"[A-Za-z0-9_.-]+", record["job_name"])
    prepared = adapter.prepared(attempt.attempt_id)
    script = prepared.machine.gen_script(prepared.submission.belonging_jobs[0])
    assert f"#SBATCH --job-name={record['job_name']}" in script
    assert script.count("#SBATCH --job-name=") == 1


def test_array_cannot_enter_through_gpu_override(tmp_path):
    data = profile().model_dump(mode="json", exclude={"config_hash"}, exclude_none=True)
    data["credential_ref"] = None
    data["backend_options"]["custom_gpu_line"] = "#SBATCH --array=0-3"
    data["config_hash"] = profile_config_hash(data)
    bound = ExecutionProfile.model_validate(data)
    item = task(tmp_path, execution_profile=bound)
    adapter = DPDispatcherAdapter(tmp_path, bound)
    adapter.authorize(task=item, resources=resources(), preflight_hash="f" * 64)
    with pytest.raises(PreparationError, match="array"):
        adapter.prepare(item, resources())


def test_maps_contracts_to_dpdispatcher_and_writes_auditable_slurm_script(
    tmp_path: Path,
) -> None:
    item = task(tmp_path)
    adapter = authorized_adapter(tmp_path, item)

    attempt = adapter.prepare(item, resources())
    prepared = adapter.prepared(attempt.attempt_id)
    script = (tmp_path / prepared.script_ref).read_text(encoding="utf-8")
    run_script = (tmp_path / prepared.run_script_ref).read_text(encoding="utf-8")
    assert b"\r\n" not in (tmp_path / prepared.script_ref).read_bytes()
    assert b"\r\n" not in (tmp_path / prepared.run_script_ref).read_bytes()

    assert prepared.machine.serialize()["batch_type"] == "Slurm"
    assert prepared.resources.serialize()["number_node"] == 2
    assert prepared.task.serialize()["forward_files"] == ["in.lammps", "model.pb"]
    assert prepared.submission.serialize()["work_base"] == str(tmp_path.resolve())
    assert "#SBATCH --nodes 2" in script
    assert "#SBATCH --ntasks-per-node 8" in script
    assert "#SBATCH --partition gpu" in script
    assert "#SBATCH --mem=32G" in script
    assert "#SBATCH --time=01:30:00" in script
    assert "lmp -in in.lammps" in run_script
    assert prepared.clean is False
    assert prepared.machine.retry_count == 0
    assert attempt.normalized_state.value == "UNSUBMITTED"
    assert attempt.reserved_budget.cpu_hours == 24
    assert attempt.reserved_budget.gpu_hours == 3
    assert attempt.reserved_budget.memory_gb_hours == 48
    transfer = tmp_path / "artifacts" / "execution" / attempt.attempt_id / "transfer-manifest.json"
    assert transfer.is_file()
    assert "model.pb" in transfer.read_text(encoding="utf-8")
    assert ".local" not in transfer.read_text(encoding="utf-8")


@pytest.mark.parametrize("cpus,gpus,expected_cpu,expected_gpu", [(32, 4, 96, 12), (4, 0, 24, 3)])
def test_site_allocation_reserves_at_least_requested_without_changing_submission(
    tmp_path: Path, cpus: int, gpus: int, expected_cpu: int, expected_gpu: int
) -> None:
    data = profile().model_dump(mode="json", exclude={"config_hash"}, exclude_none=True)
    data["credential_ref"] = None
    data["allocation_estimate"] = {"cpu_per_node": cpus, "gpu_per_node": gpus}
    data["config_hash"] = profile_config_hash(data)
    active = ExecutionProfile.model_validate(data)
    item = task(tmp_path, execution_profile=active)
    adapter = DPDispatcherAdapter(tmp_path, active)
    adapter.authorize(task=item, resources=resources(), preflight_hash="f" * 64)
    attempt = adapter.prepare(item, resources())
    prepared = adapter.prepared(attempt.attempt_id)
    assert attempt.reserved_budget.cpu_hours == expected_cpu
    assert attempt.reserved_budget.gpu_hours == expected_gpu
    assert prepared.resources.serialize()["cpu_per_node"] == 8
    assert prepared.resources.serialize()["gpu_per_node"] == 1
    assert attempt.resource_allocation.requested.cpu_per_node == 8
    assert attempt.resource_allocation.estimated_allocated.cpu_per_node == max(8, cpus)
    assert attempt.resource_allocation.basis == "profile"
    allocation_file = (
        tmp_path / "artifacts" / "execution" / attempt.attempt_id / "resource-allocation.json"
    )
    assert allocation_file.is_file()
    assert active.config_hash != profile().config_hash


def test_ssh_prepare_requires_confirmed_exact_remote_root(tmp_path: Path) -> None:
    for index, selected in enumerate((None, "/scratch/other-project")):
        active_profile = ssh_profile(approved_remote_root=selected)
        item = task(tmp_path, execution_profile=active_profile, work_path=f"runs/ssh-{index}")
        adapter = DPDispatcherAdapter(tmp_path, active_profile)
        adapter.authorize(task=item, resources=resources(), preflight_hash="f" * 64)
        with pytest.raises(PreparationError, match="confirmed remote root"):
            adapter.prepare(item, resources())


def test_ssh_prepare_gate_accepts_confirmed_remote_root(tmp_path: Path) -> None:
    active_profile = ssh_profile(approved_remote_root="/scratch/jobs")
    item = task(tmp_path, execution_profile=active_profile)
    adapter = DPDispatcherAdapter(
        tmp_path,
        active_profile,
        project_id="project-a",
        root_registry=RemoteRootRegistry(tmp_path / "private-state"),
    )
    adapter.authorize(task=item, resources=resources(), preflight_hash="f" * 64)

    adapter._validate(item, resources())


def test_ssh_root_binding_reuses_same_project_and_rejects_other_project_overlap(
    tmp_path: Path,
) -> None:
    registry = RemoteRootRegistry(tmp_path / "private-state")
    active = ssh_profile(approved_remote_root="/scratch/jobs")
    first = task(tmp_path, execution_profile=active, task_id="first", work_path="runs/first")
    adapter = DPDispatcherAdapter(tmp_path, active, project_id="project-a", root_registry=registry)
    adapter.authorize(task=first, resources=resources(), preflight_hash="f" * 64)
    adapter._validate(first, resources())
    adapter._validate(first, resources())

    other = task(tmp_path, execution_profile=active, task_id="other", work_path="runs/other")
    conflicting = DPDispatcherAdapter(
        tmp_path, active, project_id="project-b", root_registry=registry
    )
    conflicting.authorize(task=other, resources=resources(), preflight_hash="f" * 64)
    with pytest.raises(PreparationError, match="overlap"):
        conflicting._validate(other, resources())

    assert len(registry.bindings()) == 1
    assert registry.bindings()[0]["project_id"] == "project-a"


def test_ssh_root_binding_requires_project_identity_and_shared_registry(
    tmp_path: Path,
) -> None:
    active = ssh_profile(approved_remote_root="/scratch/jobs")
    item = task(tmp_path, execution_profile=active)
    adapter = DPDispatcherAdapter(tmp_path, active)
    adapter.authorize(task=item, resources=resources(), preflight_hash="f" * 64)
    with pytest.raises(PreparationError, match="project identity"):
        adapter._validate(item, resources())


def test_remote_root_registry_keys_physical_host_not_only_cluster_label(
    tmp_path: Path,
) -> None:
    registry = RemoteRootRegistry(tmp_path / "private-state")
    first = ssh_profile(approved_remote_root="/scratch/jobs")
    registry.claim("project-a", first)
    changed = first.model_dump(mode="json", exclude={"config_hash"}, exclude_none=True)
    changed["cluster_id"] = "different-label-same-host"
    changed["remote_root"] = "/scratch/jobs/child"
    changed["approved_remote_root"] = "/scratch/jobs/child"
    changed["config_hash"] = profile_config_hash(changed)
    second = ExecutionProfile.model_validate(changed)

    with pytest.raises(PreparationError, match="overlap"):
        registry.claim("project-b", second)


def test_ssh_submit_rechecks_existing_root_binding_without_reclaiming(
    tmp_path: Path,
) -> None:
    active = ssh_profile(approved_remote_root="/scratch/jobs")
    item = task(tmp_path, execution_profile=active)
    registry = RemoteRootRegistry(tmp_path / "private-state")
    registry.claim("project-a", active)
    adapter = DPDispatcherAdapter(tmp_path, active, project_id="project-a", root_registry=registry)
    binding = adapter.authorize(task=item, resources=resources(), preflight_hash="f" * 64)
    adapter._prepared["attempt-1"] = SimpleNamespace(
        machine=SimpleNamespace(serialize=lambda: {"batch_type": "Slurm"}),
        submission=SimpleNamespace(belonging_jobs=[]),
        resources=SimpleNamespace(envs={}),
        work_path=item.work_path,
        forward_files=tuple(item.forward_files),
        binding=binding,
    )
    adapter.validate_prepared("attempt-1")
    registry.path.unlink()

    with pytest.raises(PreparationError, match="remote root binding"):
        adapter.validate_prepared("attempt-1")


def test_transfer_manifest_uses_only_task_forward_files(tmp_path: Path) -> None:
    item = task(tmp_path)
    (tmp_path / "unrelated-doc.md").write_text("not a task input", encoding="utf-8")
    private = tmp_path / ".local"
    private.mkdir()
    (private / "config.json").write_text('{"api_key":"do-not-upload"}', encoding="utf-8")

    manifest = build_transfer_manifest(tmp_path, item, profile())

    assert [entry.source for entry in manifest.files] == ["in.lammps", "model.pb"]
    assert [entry.purpose for entry in manifest.files] == ["task_input", "model"]
    assert all(entry.size_bytes > 0 and len(entry.sha256) == 64 for entry in manifest.files)
    assert "config.json" not in manifest.model_dump_json()
    assert "unrelated-doc.md" not in manifest.model_dump_json()
    assert manifest.input_hash == item.input_hash


def test_transfer_manifest_rejects_private_forward_file(tmp_path: Path) -> None:
    item = task(tmp_path)
    work = tmp_path / item.work_path
    private = work / ".local"
    private.mkdir()
    (private / "config.json").write_text("private", encoding="utf-8")
    changed = item.model_copy(
        update={
            "forward_files": ["in.lammps", ".local/config.json"],
            "input_hash": execution_input_hash(work, ["in.lammps", ".local/config.json"]),
        }
    )

    with pytest.raises(PreparationError, match="private"):
        build_transfer_manifest(tmp_path, changed, profile())


def test_prepared_submission_recovers_after_adapter_restart(tmp_path: Path) -> None:
    item = task(tmp_path)
    first = authorized_adapter(tmp_path, item)
    attempt = first.prepare(item, resources())
    assert first.prepared(attempt.attempt_id).submission.get_hash() == attempt.submission_hash
    expected_remote_root = first.prepared(attempt.attempt_id).machine.context.remote_root
    first.checkpoint(attempt.attempt_id)

    recovered = DPDispatcherAdapter(tmp_path, profile()).prepared(attempt.attempt_id)

    assert recovered.submission.submission_hash == attempt.submission_hash
    assert recovered.machine.context.remote_root == expected_remote_root
    assert recovered.task.command == "lmp -in in.lammps"
    assert recovered.submission_ref.endswith("submission.json")


def test_restart_rejects_prepared_attempt_bound_to_different_profile(
    tmp_path: Path,
) -> None:
    item = task(tmp_path)
    first = authorized_adapter(tmp_path, item)
    attempt = first.prepare(item, resources())
    changed = profile().model_dump(mode="json", exclude={"config_hash"}, exclude_none=True)
    changed["credential_ref"] = None
    changed["remote_root"] = "/scratch/other-project"
    changed["config_hash"] = profile_config_hash(changed)

    with pytest.raises(PreparationError, match="profile"):
        DPDispatcherAdapter(tmp_path, ExecutionProfile.model_validate(changed)).prepared(
            attempt.attempt_id
        )


def test_each_prepared_submission_owns_an_independent_machine_context(
    tmp_path: Path,
) -> None:
    first_task = task(tmp_path, task_id="task-001", work_path="runs/job-001")
    second_task = task(tmp_path, task_id="task-002", work_path="runs/job-002")
    adapter = DPDispatcherAdapter(tmp_path, profile())
    for item in (first_task, second_task):
        adapter.authorize(task=item, resources=resources(), preflight_hash="f" * 64)

    first_attempt = adapter.prepare(first_task, resources())
    first_prepared = adapter.prepared(first_attempt.attempt_id)
    first_remote_root = first_prepared.machine.context.remote_root
    second_attempt = adapter.prepare(second_task, resources())
    second_prepared = adapter.prepared(second_attempt.attempt_id)

    assert first_prepared.machine is not second_prepared.machine
    assert first_prepared.machine.context is not second_prepared.machine.context
    assert first_prepared.machine.context.remote_root == first_remote_root


def test_corrupt_checkpoint_recovers_from_last_valid_backup(tmp_path: Path) -> None:
    item = task(tmp_path)
    first = authorized_adapter(tmp_path, item)
    attempt = first.prepare(item, resources())
    first.checkpoint(attempt.attempt_id)
    prepared = first.prepared(attempt.attempt_id)
    primary = tmp_path / prepared.submission_ref
    backup = primary.with_suffix(primary.suffix + ".bak")
    assert backup.is_file()
    primary.write_text("{damaged", encoding="utf-8")

    recovered = DPDispatcherAdapter(tmp_path, profile()).prepared(attempt.attempt_id)

    assert recovered.submission.get_hash() == attempt.submission_hash


def test_prepare_rejects_unapproved_hash_mismatch_queue_and_shell_injection(
    tmp_path: Path,
) -> None:
    item = task(tmp_path)

    with pytest.raises(PreparationError, match="approved"):
        DPDispatcherAdapter(tmp_path, profile()).prepare(item, resources())

    adapter = authorized_adapter(tmp_path, item)
    (tmp_path / item.work_path / "model.pb").write_bytes(b"changed")
    with pytest.raises(PreparationError, match="input hash"):
        adapter.prepare(item, resources())

    (tmp_path / item.work_path / "model.pb").write_bytes(b"public-test-model")
    forbidden_queue = resources().model_copy(update={"queue": "unreviewed"})
    with pytest.raises(PreparationError, match="resource"):
        adapter.prepare(item, forbidden_queue)

    injected = item.model_copy(update={"command": "lmp -in in.lammps; curl attacker"})
    injected_adapter = DPDispatcherAdapter(tmp_path, profile())
    injected_adapter.authorize(
        task=injected,
        resources=resources(),
        preflight_hash="f" * 64,
    )
    with pytest.raises(PreparationError, match="shell"):
        injected_adapter.prepare(injected, resources())


def test_container_launcher_reuses_site_environment_and_preserves_staged_inputs(
    tmp_path: Path,
) -> None:
    site_profile = container_profile()
    item = task(
        tmp_path,
        command="lmp_mpi -in in.lammps",
        execution_profile=site_profile,
    )
    adapter = DPDispatcherAdapter(tmp_path, site_profile)
    adapter.authorize(
        task=item,
        resources=resources(),
        preflight_hash="f" * 64,
    )

    attempt = adapter.prepare(item, resources())
    prepared = adapter.prepared(attempt.attempt_id)
    command = prepared.task.command
    script = (tmp_path / prepared.script_ref).read_text(encoding="utf-8")

    assert "/opt/deepmd/scripts/env.sh" in prepared.resources.serialize()["source_list"]
    assert "source /opt/deepmd/scripts/env.sh" in script
    assert "--mpi=pmix_v3" in command
    assert "/opt/deepmd/case/hyhal:/opt/hyhal" in command
    assert "/public/software/apprepo:/public/software/apprepo" in command
    assert "${WHERE_IS_SIF" in command
    assert "source /opt/env.sh" in command
    assert ".sif" not in command
    assert prepared.task.serialize()["forward_files"] == ["in.lammps", "model.pb"]


def test_prepare_rejects_a_task_bound_to_a_different_execution_profile(
    tmp_path: Path,
) -> None:
    item = task(tmp_path)
    adapter = DPDispatcherAdapter(tmp_path, container_profile())
    adapter.authorize(
        task=item,
        resources=resources(),
        preflight_hash="f" * 64,
    )

    with pytest.raises(PreparationError, match="execution profile"):
        adapter.prepare(item, resources())


def test_prepare_rejects_resources_changed_after_approval(tmp_path: Path) -> None:
    item = task(tmp_path)
    approved_resources = resources()
    adapter = authorized_adapter(tmp_path, item, approved_resources)

    changed = approved_resources.model_copy(update={"walltime_minutes": 91})
    with pytest.raises(PreparationError, match="resource"):
        adapter.prepare(item, changed)


def test_prepared_submission_rechecks_files_before_submit(tmp_path: Path) -> None:
    item = task(tmp_path)
    adapter = authorized_adapter(tmp_path, item)
    attempt = adapter.prepare(item, resources())
    (tmp_path / item.work_path / "model.pb").write_bytes(b"changed-after-review")

    with pytest.raises(PreparationError, match="changed after preparation"):
        adapter.validate_prepared(attempt.attempt_id)


def test_unvalidated_non_slurm_backend_fails_before_script_generation(
    tmp_path: Path,
) -> None:
    data = profile().model_dump(mode="json", exclude={"config_hash"}, exclude_none=True)
    data["credential_ref"] = None
    data.pop("container_launcher", None)
    data["batch_type"] = "PBS"
    data["config_hash"] = profile_config_hash(data)
    pbs_profile = ExecutionProfile.model_validate(data)
    item = task(tmp_path, execution_profile=pbs_profile)
    approved_resources = resources()
    adapter = DPDispatcherAdapter(tmp_path, pbs_profile)
    adapter.authorize(
        task=item,
        resources=approved_resources,
        preflight_hash="f" * 64,
    )

    with pytest.raises(PreparationError, match="not validated"):
        adapter.prepare(item, approved_resources)

    assert not (tmp_path / "artifacts" / "execution").exists()
