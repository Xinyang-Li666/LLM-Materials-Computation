from copy import deepcopy
from pathlib import Path

import pytest
from llm_materials.execution.models import (
    BatchType,
    BindMount,
    ContainerLauncher,
    ContextType,
    ExecutionProfile,
    ExecutionTask,
    ResourceRequest,
    profile_config_hash,
)
from pydantic import ValidationError
from yaml import safe_load

ROOT = Path(__file__).parents[3]


def profile_data(**updates: object) -> dict[str, object]:
    data: dict[str, object] = {
        "profile_id": "slurm-local-001",
        "cluster_id": "research-cluster-a",
        "batch_type": "Slurm",
        "context_type": "LocalContext",
        "local_root": "/srv/llm-materials/staging",
        "remote_root": "/scratch/llm-materials",
        "queue_allowlist": ["gpu", "debug"],
        "backend_options": {"retry_count": 0},
        "credential_ref": None,
    }
    data.update(updates)
    data["config_hash"] = profile_config_hash(data)
    return data


def test_slurm_local_context_and_secondary_ssh_context_are_distinct() -> None:
    local = ExecutionProfile.model_validate(profile_data())
    ssh_data = profile_data(
        profile_id="slurm-secondary-ssh",
        context_type="SSHContext",
        backend_options={"hostname": "login.cluster.example", "port": 22, "retry_count": 0},
        credential_ref="secret://hpc/research-cluster-a",
    )
    ssh = ExecutionProfile.model_validate(ssh_data)

    assert local.context_type is ContextType.LOCAL
    assert local.credential_ref is None
    assert ssh.context_type is ContextType.SSH
    assert ssh.credential_ref == "secret://hpc/research-cluster-a"
    assert {item.value for item in BatchType} >= {"Slurm", "PBS", "LSF", "JHUniScheduler"}


def test_ssh_profile_accepts_native_windows_local_workspace() -> None:
    data = profile_data(
        context_type="SSHContext",
        local_root=r"D:\research\llm-materials\workspace",
        backend_options={"hostname": "login.cluster.example", "port": 22, "retry_count": 0},
        credential_ref="secret://hpc/research-cluster-a",
    )

    profile = ExecutionProfile.model_validate(data)

    assert profile.local_root == r"D:\research\llm-materials\workspace"


def test_allocation_estimate_is_hash_bound_and_old_profiles_keep_identity() -> None:
    original = profile_data()
    assert profile_config_hash(original | {"allocation_estimate": None}) == original["config_hash"]
    estimated = profile_data(allocation_estimate={"cpu_per_node": 48, "gpu_per_node": 2})
    parsed = ExecutionProfile.model_validate(estimated)
    assert parsed.allocation_estimate.cpu_per_node == 48
    changed = deepcopy(estimated)
    changed["allocation_estimate"]["cpu_per_node"] = 64
    with pytest.raises(ValidationError, match="config_hash"):
        ExecutionProfile.model_validate(changed)
    with pytest.raises(ValidationError):
        ExecutionProfile.model_validate(
            profile_data(allocation_estimate={"cpu_per_node": 0, "gpu_per_node": -1})
        )


def test_lammps_executable_is_optional_for_legacy_profiles_and_hash_bound() -> None:
    legacy = ExecutionProfile.model_validate(profile_data())
    assert legacy.lammps_executable is None
    configured_data = profile_data(lammps_executable="lmp_mpi")
    configured = ExecutionProfile.model_validate(configured_data)
    assert configured.lammps_executable == "lmp_mpi"
    assert (
        profile_config_hash(configured_data | {"lammps_executable": "lmp"})
        != configured.config_hash
    )


def test_profile_rejects_plaintext_credentials_and_tampered_hash() -> None:
    secret = profile_data(backend_options={"password": "plaintext"})
    with pytest.raises(ValidationError, match="secret"):
        ExecutionProfile.model_validate(secret)

    tampered = profile_data()
    tampered["remote_root"] = "/different/path"
    with pytest.raises(ValidationError, match="config_hash"):
        ExecutionProfile.model_validate(tampered)

    with pytest.raises(ValidationError, match="retry_count"):
        ExecutionProfile.model_validate(profile_data(backend_options={"retry_count": 1}))


@pytest.mark.parametrize("path", ["../escape", "/srv/work/../escape", "relative/path"])
def test_profile_rejects_unbounded_server_paths(path: str) -> None:
    with pytest.raises(ValidationError, match="absolute POSIX"):
        ExecutionProfile.model_validate(profile_data(local_root=path))


def test_resources_have_explicit_units_and_bounded_queue() -> None:
    resources = ResourceRequest(
        nodes=1,
        cpu_per_node=16,
        gpu_per_node=1,
        memory_gb=64,
        walltime_minutes=120,
        queue="gpu",
        group_size=1,
        parallel_degree=1,
        environment_modules=["cuda/12.4"],
        source_files=["/opt/site/env/deepmd.sh"],
        environment_values={"OMP_NUM_THREADS": "16"},
    )
    assert resources.memory_gb == 64
    assert resources.walltime_minutes == 120

    no_unit = deepcopy(resources.model_dump())
    no_unit["memory"] = no_unit.pop("memory_gb")
    with pytest.raises(ValidationError):
        ResourceRequest.model_validate(no_unit)

    with pytest.raises(ValidationError, match="absolute POSIX"):
        ResourceRequest.model_validate(resources.model_dump() | {"source_files": ["env/deepmd.sh"]})


def test_task_paths_are_relative_and_expected_outputs_are_declared() -> None:
    task = ExecutionTask(
        task_id="elastic-001",
        run_id="run-001",
        execution_profile_id="test-profile",
        execution_profile_hash="c" * 64,
        command="lmp -in in.elastic",
        work_path="runs/elastic-001",
        forward_files=["in.elastic", "structure.data", "model.pb"],
        backward_files=["log.lammps", "result.json"],
        expected_outputs=["result.json"],
        input_hash="a" * 64,
        approval_hash="b" * 64,
        dependencies=[],
    )
    assert task.expected_outputs == ["result.json"]

    with pytest.raises(ValidationError, match="relative"):
        task.model_copy(update={"work_path": "../outside"}).model_validate(
            {**task.model_dump(), "work_path": "../outside"}
        )


def test_legacy_task_without_profile_binding_remains_readable_for_recovery() -> None:
    task = ExecutionTask.model_validate(
        {
            "task_id": "legacy-task",
            "run_id": "legacy-run",
            "command": "lmp -in in.lammps",
            "work_path": "runs/legacy-task",
            "forward_files": ["in.lammps"],
            "backward_files": ["result.json"],
            "expected_outputs": ["result.json"],
            "input_hash": "a" * 64,
            "approval_hash": "b" * 64,
            "dependencies": [],
        }
    )

    assert task.execution_profile_id is None
    assert task.execution_profile_hash is None

    with pytest.raises(ValidationError, match="profile binding"):
        ExecutionTask.model_validate(
            task.model_dump() | {"execution_profile_id": "partial-profile"}
        )


def test_server_local_slurm_example_is_a_valid_profile() -> None:
    path = ROOT / "examples" / "profiles" / "slurm.example.yaml"
    profile = ExecutionProfile.model_validate(safe_load(path.read_text(encoding="utf-8")))

    assert profile.batch_type is BatchType.SLURM
    assert profile.context_type is ContextType.LOCAL


def test_deepmd_container_slurm_example_is_a_valid_profile() -> None:
    path = ROOT / "examples" / "profiles" / "slurm.deepmd-container.example.yaml"
    profile = ExecutionProfile.model_validate(safe_load(path.read_text(encoding="utf-8")))

    assert profile.container_launcher is not None
    assert profile.container_launcher.image_env_var == "WHERE_IS_SIF"
    assert profile.container_launcher.mpi_type == "pmix_v3"


def test_container_launcher_uses_an_environment_owned_image_and_site_settings() -> None:
    launcher = ContainerLauncher(
        environment_script="/opt/deepmd/scripts/env.sh",
        image_env_var="WHERE_IS_SIF",
        mpi_type="pmix_v3",
        runtime="singularity",
        binds=(
            BindMount(source="/opt/deepmd/case/hyhal", target="/opt/hyhal"),
            BindMount(source="/public/software/apprepo", target="/public/software/apprepo"),
        ),
        container_environment_script="/opt/env.sh",
    )
    profile = ExecutionProfile.model_validate(profile_data(container_launcher=launcher))

    assert profile.container_launcher == launcher
    assert profile.container_launcher.image_env_var == "WHERE_IS_SIF"
    assert ".sif" not in profile.model_dump_json()


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("environment_script", "relative/env.sh", "absolute POSIX"),
        ("image_env_var", "WHERE_IS_SIF;rm", "environment variable"),
        ("mpi_type", "pmi2 && bad", "MPI type"),
    ],
)
def test_container_launcher_rejects_unbounded_site_values(
    field: str, value: str, message: str
) -> None:
    data: dict[str, object] = {
        "environment_script": "/opt/deepmd/scripts/env.sh",
        "image_env_var": "WHERE_IS_SIF",
        "mpi_type": "pmix_v3",
        "runtime": "singularity",
        "binds": [],
        "container_environment_script": "/opt/env.sh",
    }
    data[field] = value

    with pytest.raises(ValidationError, match=message):
        ContainerLauncher.model_validate(data)
