from pathlib import Path

import pytest
from llm_materials.execution.dispatcher import (
    DPDispatcherAdapter,
    PreparationError,
    validate_site_script,
)
from llm_materials.execution.models import ExecutionProfile, profile_config_hash
from llm_materials.validation.capabilities import LammpsRuntimeProfile

from tests.unit.validation.test_preflight import make_package, runtime


def execution_profile() -> ExecutionProfile:
    data: dict[str, object] = {
        "profile_id": "slurm-preflight-test",
        "cluster_id": "cluster-test",
        "batch_type": "Slurm",
        "context_type": "LocalContext",
        "local_root": "/srv/llm-materials/staging",
        "remote_root": "/scratch/llm-materials",
        "queue_allowlist": ["debug"],
        "backend_options": {"retry_count": 0},
        "credential_ref": None,
    }
    data["config_hash"] = profile_config_hash(data)
    return ExecutionProfile.model_validate(data)


def container_execution_profile() -> ExecutionProfile:
    data: dict[str, object] = {
        "profile_id": "slurm-container-test",
        "cluster_id": "cluster-test",
        "batch_type": "Slurm",
        "context_type": "LocalContext",
        "local_root": "/srv/llm-materials/staging",
        "remote_root": "/scratch/llm-materials",
        "queue_allowlist": ["debug"],
        "backend_options": {
            "retry_count": 0,
            "custom_gpu_line": "#SBATCH --gres=dcu:1",
            "task_outlog": "out.log",
            "module_purge": True,
        },
        "credential_ref": None,
        "container_launcher": {
            "environment_script": "/opt/site/env.sh",
            "image_env_var": "WHERE_IS_SIF",
            "mpi_type": "pmix_v3",
            "runtime": "singularity",
            "binds": [
                {
                    "source": "/opt/site/hyhal",
                    "target": "/opt/hyhal",
                    "read_only": False,
                }
            ],
            "container_environment_script": "/opt/env.sh",
        },
    }
    data["config_hash"] = profile_config_hash(data)
    return ExecutionProfile.model_validate(data)


def test_preflight_package_generates_a_dpdispatcher_slurm_job_without_submitting(
    tmp_path: Path,
) -> None:
    profile = execution_profile()
    runtime_data = runtime().model_dump(
        exclude={"content_hash", "execution_profile_id", "execution_profile_hash"}
    )
    runtime_profile = LammpsRuntimeProfile.create(
        **runtime_data,
        execution_profile_id=profile.profile_id,
        execution_profile_hash=profile.config_hash,
    )
    package = make_package(tmp_path, runtime_profile=runtime_profile)
    adapter = DPDispatcherAdapter(tmp_path, profile)
    adapter.authorize(
        task=package.task,
        resources=package.resources,
        preflight_hash=package.binding.binding_hash,
    )

    attempt = adapter.prepare(package.task, package.resources)
    prepared = adapter.prepared(attempt.attempt_id)
    script = (tmp_path / prepared.script_ref).read_text(encoding="utf-8")

    assert attempt.normalized_state.value == "UNSUBMITTED"
    assert prepared.task.command == "lmp_mpi -in in.preflight.lammps"
    assert "#SBATCH --partition debug" in script
    assert "#SBATCH --time=00:05:00" in script


def test_container_job_matches_verified_login_shell_dcu_and_outlog_contract(
    tmp_path: Path,
) -> None:
    profile = container_execution_profile()
    runtime_data = runtime().model_dump(
        exclude={"content_hash", "execution_profile_id", "execution_profile_hash"}
    )
    runtime_profile = LammpsRuntimeProfile.create(
        **runtime_data,
        execution_profile_id=profile.profile_id,
        execution_profile_hash=profile.config_hash,
    )
    package = make_package(tmp_path, runtime_profile=runtime_profile)
    adapter = DPDispatcherAdapter(tmp_path, profile)
    adapter.authorize(
        task=package.task,
        resources=package.resources,
        preflight_hash=package.binding.binding_hash,
    )

    attempt = adapter.prepare(package.task, package.resources)
    prepared = adapter.prepared(attempt.attempt_id)
    script = (tmp_path / prepared.script_ref).read_text(encoding="utf-8")

    assert "bash -lc" in prepared.task.command
    assert prepared.task.outlog == "out.log"
    assert "#SBATCH --gres=dcu:1" in script
    assert "#SBATCH --gres=gpu:0" not in script
    assert "module purge" in script
    assert script.index("module purge") < script.index("source /opt/site/env.sh")
    assert "module_purge" not in adapter._machine_dict()["remote_profile"]
    recovered = DPDispatcherAdapter(tmp_path, profile).prepared(attempt.attempt_id)
    assert [task.serialize() for task in recovered.submission.belonging_tasks] == [
        prepared.task.serialize()
    ]


def test_site_profile_rejects_wrong_module_and_launcher_order() -> None:
    profile = container_execution_profile()
    with pytest.raises(PreparationError, match="module purge"):
        validate_site_script(
            profile,
            "source /opt/site/env.sh\nmodule purge\n",
            "srun --mpi=pmix_v3 singularity exec image.sif lmp_mpi",
        )
    with pytest.raises(PreparationError, match="container launcher"):
        validate_site_script(
            profile,
            "module purge\nsource /opt/site/env.sh\n",
            "lmp_mpi -in in.preflight.lammps",
        )
