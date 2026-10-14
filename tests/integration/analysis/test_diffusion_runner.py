from __future__ import annotations

import hashlib
from pathlib import Path

from llm_materials.analysis.diffusion_models import DiffusionAnalysisParameters, TrajectoryContract
from llm_materials.analysis.models import (
    AnalysisRequest,
    TerminalStatus,
    UnitSystem,
    VolumeDefinition,
)
from llm_materials.analysis.runner import AnalysisArtifactMap, run_analysis


def _dump(path: Path) -> str:
    import numpy as np

    rng = np.random.default_rng(1729)
    positions = np.cumsum(rng.normal(0, 0.02, size=(3200, 3)), axis=0)
    frames = []
    for step, xyz in enumerate(positions):
        frames.append(
            f"""ITEM: TIMESTEP
{step}
ITEM: NUMBER OF ATOMS
1
ITEM: BOX BOUNDS pp pp pp
-1000 1000
-1000 1000
-1000 1000
ITEM: ATOMS id type x y z xu yu zu ix iy iz
1 2 {xyz[0]} {xyz[1]} {xyz[2]} {xyz[0]} {xyz[1]} {xyz[2]} 0 0 0
"""
        )
    content = "".join(frames).encode()
    path.write_bytes(content)
    return hashlib.sha256(content).hexdigest()


def test_diffusion_runner_writes_record_plots_and_csv_with_cache_identity(tmp_path: Path) -> None:
    trajectory_path = tmp_path / "trajectory.lammpstrj"
    digest = _dump(trajectory_path)
    reference = "artifact://replica-1/trajectory"
    trajectory = TrajectoryContract(
        time_unit="ps",
        length_unit="angstrom",
        timestep_ps=0.001,
        expected_stride_steps=1,
        lammps_type_map={2: "Al"},
        masses_amu={"Al": 26.9815385},
        cell_relative_tolerance=1e-5,
        segment_refs=(reference,),
        segment_hashes={reference: digest},
    )
    diffusion_parameters = DiffusionAnalysisParameters(
        selection="Al",
        maximum_lag_ps=0.05,
        block_length_ps=0.2,
        minimum_blocks=8,
        bootstrap_samples=200,
        bootstrap_seed=1730,
        maximum_working_memory_bytes=100_000_000,
        window_mode="diagnostic_split",
    )
    request = AnalysisRequest(
        analysis_id="diffusion-runner-test",
        study_id="diffusion-test",
        property_kind="diffusion",
        run_refs=("run://replica-1",),
        artifact_refs=(reference,),
        artifact_hashes={reference: digest},
        recipe_ref="recipe://atomic-self-diffusion-msd/v1",
        parameters={
            "diffusion_analysis": diffusion_parameters.model_dump(mode="json"),
            "trajectory_contract": trajectory.model_dump(mode="json"),
            "production_qualification": None,
        },
        unit_system=UnitSystem(
            time="ps", length="angstrom", energy="eV", pressure="GPa", volume="angstrom^3"
        ),
        volume_definition=VolumeDefinition(method="constant", source_ref="parameter://fixed-cell"),
        output_root="analysis/diffusion-runner-test",
    )
    source_dir = tmp_path / "inputs"
    source_dir.mkdir()
    staged_trajectory = source_dir / trajectory_path.name
    staged_trajectory.write_bytes(trajectory_path.read_bytes())
    request_path = source_dir / "analysis-request.json"
    map_path = source_dir / "artifact-map.json"
    request_path.write_text(request.model_dump_json(), encoding="utf-8")
    artifact_map = AnalysisArtifactMap(files={reference: staged_trajectory.name})
    map_path.write_text(artifact_map.model_dump_json(), encoding="utf-8")
    output = tmp_path / "analysis"

    record = run_analysis(request_path, map_path, output)

    assert record.terminal_status is TerminalStatus.PROVISIONAL_RESULT
    qualifications = record.statistics["diffusion_result"]["qualification"]
    assert qualifications["execution"]["status"] == "missing"
    assert qualifications["execution"]["reason_codes"] == ["EXECUTION_RECEIPT_NOT_PROVIDED"]
    assert qualifications["phase"]["status"] == "missing"
    assert qualifications["model"]["status"] == "missing"
    assert (output / "analysis-record.json").is_file()
    assert (output / "diffusion-msd-data.json").is_file()
    assert (output / "diffusion-msd.svg").is_file()
    assert (output / "diffusion-results.csv").is_file()
    assert (output / "diffusion-arrhenius.svg").is_file()
    assert "PRODUCTION_QUALIFICATION_MISSING" in record.quality_gates[0].failure_codes
    estimate_kinds = {
        item["estimate_kind"] for item in record.statistics["diffusion_result"]["estimates"]
    }
    assert "full_segment" in estimate_kinds
    if "block_mean" not in estimate_kinds:
        assert all(
            item["confidence_interval_A2_per_ps"] is None
            for item in record.statistics["diffusion_result"]["estimates"]
        )
    cached = run_analysis(request_path, map_path, output)
    assert cached.content_hash == record.content_hash
