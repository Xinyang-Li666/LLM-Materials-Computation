from __future__ import annotations

import pytest
from llm_materials.analysis.models import AnalysisRequest, UnitSystem, VolumeDefinition
from llm_materials.analysis.runner import (
    AnalysisArtifactMap,
    ServerAnalysisSource,
    build_analysis_execution_package,
)
from llm_materials.execution.models import ResourceRequest
from pydantic import ValidationError


def _request(reference: str) -> AnalysisRequest:
    return AnalysisRequest(
        analysis_id="server-diffusion-analysis",
        study_id="server-diffusion-test",
        property_kind="diffusion",
        run_refs=("run://replica-1",),
        artifact_refs=(reference,),
        artifact_hashes={reference: "a" * 64},
        recipe_ref="recipe://atomic-self-diffusion-msd/v1",
        parameters={"server_analysis": True},
        unit_system=UnitSystem(
            time="ps", length="angstrom", energy="eV", pressure="GPa", volume="angstrom^3"
        ),
        volume_definition=VolumeDefinition(method="constant", source_ref="parameter://cell"),
        output_root="analysis/server-diffusion-analysis",
    )


def _resources() -> ResourceRequest:
    return ResourceRequest(
        nodes=1,
        cpu_per_node=4,
        gpu_per_node=0,
        memory_gb=8,
        walltime_minutes=60,
        queue="test",
        group_size=1,
        parallel_degree=1,
        environment_modules=[],
        source_files=[],
        environment_values={},
    )


def test_server_resident_trajectory_is_not_added_to_upload_file_list() -> None:
    reference = "artifact://replica-1/production"
    source = ServerAnalysisSource(
        parent_task_id="production-replica-1",
        parent_attempt_id="attempt-1",
        path="/work/home/user/study/replica-1/production.lammpstrj",
        approved_root="/work/home/user/study/replica-1",
        sha256="a" * 64,
        size_bytes=10_000_000_000,
        stage="production",
        terminal_state="FINISHED",
        persistent=True,
        closed=True,
    )
    artifact_map = AnalysisArtifactMap(files={}, server_sources={reference: source})
    package = build_analysis_execution_package(
        request=_request(reference),
        artifact_map=artifact_map,
        dependency_task_ids=("production-replica-1",),
        resources=_resources(),
        approval_hash="b" * 64,
    )
    assert package.task.forward_files == ["analysis-request.json", "artifact-map.json"]
    assert all("production.lammpstrj" not in name for name in package.task.forward_files)


@pytest.mark.parametrize(
    "overrides",
    [
        {"path": "/scratch/run/production.lammpstrj", "approved_root": "/scratch/run"},
        {"path": "/work/home/user/other/production.lammpstrj"},
        {"closed": False},
    ],
)
def test_server_source_rejects_scratch_escape_and_open_artifacts(
    overrides: dict[str, object],
) -> None:
    data: dict[str, object] = {
        "parent_task_id": "production-task",
        "parent_attempt_id": "attempt-1",
        "path": "/work/home/user/study/replica/production.lammpstrj",
        "approved_root": "/work/home/user/study/replica",
        "sha256": "a" * 64,
        "size_bytes": 100,
        "stage": "production",
        "terminal_state": "FINISHED",
        "persistent": True,
        "closed": True,
    }
    data.update(overrides)
    with pytest.raises(ValidationError):
        ServerAnalysisSource.model_validate(data)
