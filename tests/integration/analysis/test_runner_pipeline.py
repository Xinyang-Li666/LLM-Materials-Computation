import json
from pathlib import Path

import pytest
from llm_materials.analysis.io import sha256_file
from llm_materials.analysis.models import (
    AnalysisRequest,
    TerminalStatus,
    UnitSystem,
    VolumeDefinition,
)
from llm_materials.analysis.runner import (
    AnalysisArtifactMap,
    AnalysisRunError,
    build_analysis_execution_package,
    run_analysis,
)
from llm_materials.execution.models import ResourceRequest
from llm_materials.recipes.base import PropertyKind
from pymatgen.core import Lattice, Structure


def write_observations(path: Path) -> None:
    diagonal = (500.0, 500.0, 500.0, 175.0, 175.0, 175.0)
    rows = []
    for mode, modulus in enumerate(diagonal):
        for strain in (-0.01, -0.005, 0.005, 0.01):
            rows.append(
                {
                    "task_id": f"elastic-{mode}-{strain:+.3f}",
                    "engineering_strain": [
                        strain if column == mode else 0.0 for column in range(6)
                    ],
                    "stress_GPa": [modulus * strain if row == mode else 0.0 for row in range(6)],
                }
            )
    path.write_text(json.dumps(rows), encoding="utf-8")


def write_structure(path: Path) -> None:
    structure = Structure(Lattice.cubic(4.05), ["Al"], [[0.0, 0.0, 0.0]])
    structure.to(filename=path, fmt="poscar")


def request(
    path: Path,
    analysis_id: str = "elastic-analysis-001",
    structure_path: Path | None = None,
) -> AnalysisRequest:
    artifact_ref = "artifact://elastic/observations"
    artifact_refs = [artifact_ref]
    artifact_hashes = {artifact_ref: sha256_file(path)}
    parameters: dict[str, object] = {
        "max_relative_fit_residual": 0.02,
        "max_positive_negative_asymmetry": 0.05,
        "external_pressure_GPa": 0.0,
    }
    if structure_path is not None:
        structure_ref = "artifact://elastic/equilibrium-structure"
        artifact_refs.append(structure_ref)
        artifact_hashes[structure_ref] = sha256_file(structure_path)
        parameters.update(
            {
                "equilibrium_structure_ref": structure_ref,
                "crystal_symmetry": {
                    "required": True,
                    "symprec_A": 0.01,
                    "max_relative_projection_deviation": 0.05,
                },
            }
        )
    return AnalysisRequest(
        analysis_id=analysis_id,
        study_id="study-hfc-elastic",
        property_kind=PropertyKind.ELASTIC,
        run_refs=("run://elastic-reference", "run://elastic-strains"),
        artifact_refs=tuple(artifact_refs),
        artifact_hashes=artifact_hashes,
        recipe_ref="recipe://elastic-finite-strain/v1",
        parameters=parameters,
        unit_system=UnitSystem(
            time="ps", length="angstrom", energy="eV", pressure="GPa", volume="angstrom^3"
        ),
        volume_definition=VolumeDefinition(
            method="cell_determinant", source_ref="artifact://elastic/observations"
        ),
        output_root=f"analyses/{analysis_id}",
    )


def resources() -> ResourceRequest:
    return ResourceRequest(
        nodes=1,
        cpu_per_node=4,
        gpu_per_node=0,
        memory_gb=8,
        walltime_minutes=30,
        queue="normal",
        group_size=1,
        parallel_degree=1,
        environment_modules=[],
        source_files=["/work/home/dfz05/LXY/LLM-MC/env/llm-mc.sh"],
        environment_values={},
    )


def test_analysis_request_becomes_dependency_bound_execution_package(tmp_path: Path) -> None:
    observations = tmp_path / "elastic-observations.json"
    write_observations(observations)
    analysis_request = request(observations)
    artifact_map = AnalysisArtifactMap(
        files={"artifact://elastic/observations": "elastic-observations.json"}
    )

    package = build_analysis_execution_package(
        request=analysis_request,
        artifact_map=artifact_map,
        dependency_task_ids=("simulate-reference", "simulate-strains"),
        resources=resources(),
        approval_hash="b" * 64,
        execution_profile_id="tycs-dcu-v1",
        execution_profile_hash="c" * 64,
    )

    assert package.task.task_id == "analysis-elastic-analysis-001"
    assert package.task.dependencies == ["simulate-reference", "simulate-strains"]
    assert package.task.work_path == "analyses/elastic-analysis-001"
    assert package.task.forward_files == [
        "analysis-request.json",
        "artifact-map.json",
        "elastic-observations.json",
    ]
    assert package.task.expected_outputs == [
        "analysis-record.json",
        "elastic-figure-data.json",
        "elastic-stress-strain.svg",
    ]
    assert package.resources.gpu_per_node == 0
    assert package.resources.walltime_minutes == 30


def test_runner_validates_hash_and_writes_record_and_reproducible_figure(tmp_path: Path) -> None:
    observations = tmp_path / "elastic-observations.json"
    write_observations(observations)
    analysis_request = request(observations)
    request_path = tmp_path / "analysis-request.json"
    map_path = tmp_path / "artifact-map.json"
    request_path.write_text(analysis_request.model_dump_json(indent=2), encoding="utf-8")
    map_path.write_text(
        AnalysisArtifactMap(
            files={"artifact://elastic/observations": "elastic-observations.json"}
        ).model_dump_json(indent=2),
        encoding="utf-8",
    )

    record = run_analysis(request_path, map_path, tmp_path / "outputs")

    assert record.analysis_id == analysis_request.analysis_id
    assert record.terminal_status is TerminalStatus.VERIFIED_RESULT
    output_root = tmp_path / "outputs"
    assert (output_root / "analysis-record.json").is_file()
    assert (output_root / "elastic-figure-data.json").is_file()
    svg = (output_root / "elastic-stress-strain.svg").read_text(encoding="utf-8")
    assert record.content_hash in svg
    assert svg == (output_root / "elastic-stress-strain.svg").read_text(encoding="utf-8")

    observations.write_text("[]", encoding="utf-8")
    with pytest.raises(AnalysisRunError, match="hash mismatch"):
        run_analysis(request_path, map_path, tmp_path / "corrupt-output")


def test_geometry_aware_recipe_cannot_verify_without_output_cells(tmp_path: Path) -> None:
    observations = tmp_path / "elastic-observations.json"
    write_observations(observations)
    analysis_request = request(observations).model_copy(
        update={"recipe_ref": "recipe://elastic-finite-strain/v2"}
    )
    request_path = tmp_path / "analysis-request.json"
    map_path = tmp_path / "artifact-map.json"
    request_path.write_text(analysis_request.model_dump_json(), encoding="utf-8")
    map_path.write_text(
        AnalysisArtifactMap(
            files={"artifact://elastic/observations": "elastic-observations.json"}
        ).model_dump_json(),
        encoding="utf-8",
    )

    record = run_analysis(request_path, map_path, tmp_path / "outputs")

    assert record.terminal_status is TerminalStatus.INCONCLUSIVE
    assert not record.claims
    assert any(
        gate.gate_id == "elastic-input-geometry"
        and "MISSING_GEOMETRY_EVIDENCE" in gate.failure_codes
        for gate in record.quality_gates
    )


@pytest.mark.parametrize("corrupt_xy", [False, True])
def test_geometry_aware_analysis_uses_actual_lammps_cells(tmp_path: Path, corrupt_xy: bool) -> None:
    observations = tmp_path / "elastic-observations.json"
    write_observations(observations)
    rows = json.loads(observations.read_text(encoding="utf-8"))
    geometry_refs: dict[str, str] = {}
    artifact_map = {"artifact://elastic/observations": observations.name}
    hashes = {"artifact://elastic/observations": sha256_file(observations)}
    for index, row in enumerate(rows):
        strain = row["engineering_strain"]
        lengths = [4.0 * (1.0 + strain[axis]) for axis in range(3)]
        yz, xz, xy = (4.0 * strain[axis] for axis in (3, 4, 5))
        if corrupt_xy and index == 20:
            xz += 0.04
        path = tmp_path / f"deformed-{index}.data"
        path.write_text(
            "LAMMPS data\n"
            f"0 {lengths[0]} xlo xhi\n"
            f"0 {lengths[1]} ylo yhi\n"
            f"0 {lengths[2]} zlo zhi\n"
            f"{xy} {xz} {yz} xy xz yz\n",
            encoding="utf-8",
        )
        ref = f"artifact://elastic/geometry/{index}"
        geometry_refs[row["task_id"]] = ref
        artifact_map[ref] = path.name
        hashes[ref] = sha256_file(path)
    base = request(observations)
    analysis_request = AnalysisRequest.model_validate(
        {
            **base.model_dump(mode="python"),
            "recipe_ref": "recipe://elastic-finite-strain/v2",
            "artifact_refs": tuple(artifact_map),
            "artifact_hashes": hashes,
            "parameters": {
                **base.parameters,
                "elastic_geometry": {
                    "reference_cell": [[4.0, 0.0, 0.0], [0.0, 4.0, 0.0], [0.0, 0.0, 4.0]],
                    "task_artifacts": geometry_refs,
                },
            },
        }
    )
    request_path = tmp_path / "analysis-request.json"
    map_path = tmp_path / "artifact-map.json"
    request_path.write_text(analysis_request.model_dump_json(), encoding="utf-8")
    map_path.write_text(AnalysisArtifactMap(files=artifact_map).model_dump_json(), encoding="utf-8")

    record = run_analysis(request_path, map_path, tmp_path / "outputs")
    geometry_gate = next(
        gate for gate in record.quality_gates if gate.gate_id == "elastic-input-geometry"
    )

    assert geometry_gate.metrics["checked_count"] == 24
    task_checks = geometry_gate.metrics["task_checks"]
    assert len(task_checks) == 24
    assert task_checks[rows[20]["task_id"]]["evidence_ref"] == geometry_refs[rows[20]["task_id"]]
    assert task_checks[rows[20]["task_id"]]["target_tensor"][0][2] == 0
    assert task_checks[rows[20]["task_id"]]["tolerance"] > 0
    if corrupt_xy:
        assert record.terminal_status is TerminalStatus.INCONCLUSIVE
        assert not record.claims
        assert geometry_gate.metrics["invalid_task_ids"] == [rows[20]["task_id"]]
        assert task_checks[rows[20]["task_id"]]["actual_tensor"][0][2] != 0
    else:
        assert record.terminal_status is TerminalStatus.VERIFIED_RESULT
        assert geometry_gate.metrics["invalid_task_ids"] == []


def test_new_analysis_id_reuses_simulation_dependencies_without_resubmission(
    tmp_path: Path,
) -> None:
    observations = tmp_path / "elastic-observations.json"
    write_observations(observations)
    artifact_map = AnalysisArtifactMap(
        files={"artifact://elastic/observations": "elastic-observations.json"}
    )
    dependencies = ("simulate-reference", "simulate-strains")
    budget = resources()
    first = build_analysis_execution_package(
        request=request(observations, "analysis-001"),
        artifact_map=artifact_map,
        dependency_task_ids=dependencies,
        resources=budget,
        approval_hash="b" * 64,
    )
    second = build_analysis_execution_package(
        request=request(observations, "analysis-002"),
        artifact_map=artifact_map,
        dependency_task_ids=dependencies,
        resources=budget,
        approval_hash="b" * 64,
    )

    assert first.task.task_id != second.task.task_id
    assert first.task.dependencies == second.task.dependencies
    assert first.task.input_hash != second.task.input_hash


def test_runner_projects_tensor_from_hash_bound_equilibrium_structure(tmp_path: Path) -> None:
    observations = tmp_path / "elastic-observations.json"
    structure = tmp_path / "POSCAR"
    write_observations(observations)
    write_structure(structure)
    analysis_request = request(observations, structure_path=structure)
    request_path = tmp_path / "analysis-request.json"
    map_path = tmp_path / "artifact-map.json"
    request_path.write_text(analysis_request.model_dump_json(indent=2), encoding="utf-8")
    map_path.write_text(
        AnalysisArtifactMap(
            files={
                "artifact://elastic/observations": "elastic-observations.json",
                "artifact://elastic/equilibrium-structure": "POSCAR",
            }
        ).model_dump_json(indent=2),
        encoding="utf-8",
    )

    package = build_analysis_execution_package(
        request=analysis_request,
        artifact_map=AnalysisArtifactMap.model_validate_json(map_path.read_text(encoding="utf-8")),
        dependency_task_ids=("simulate-reference", "simulate-strains"),
        resources=resources(),
        approval_hash="b" * 64,
    )
    record = run_analysis(request_path, map_path, tmp_path / "outputs")

    assert package.task.forward_files[-1] == "POSCAR"
    assert [gate.gate_id for gate in record.quality_gates] == [
        "elastic-fit-quality",
        "elastic-crystal-symmetry",
    ]
    symmetry = record.statistics["elastic_symmetry"]
    assert isinstance(symmetry, dict)
    assert symmetry["crystal_system"] == "cubic"
    assert symmetry["space_group_number"] == 221
    assert symmetry["projected_tensor_GPa"]
    assert symmetry["independent_constants_GPa"]
    assert record.analyzer_version == "elastic-analyzer-v2"


def test_runner_rejects_required_symmetry_without_structure_reference(tmp_path: Path) -> None:
    observations = tmp_path / "elastic-observations.json"
    write_observations(observations)
    analysis_request = request(observations).model_copy(
        update={
            "parameters": {
                "equilibrium_structure_ref": "artifact://elastic/equilibrium-structure",
                "crystal_symmetry": {"required": True},
            }
        }
    )
    request_path = tmp_path / "analysis-request.json"
    map_path = tmp_path / "artifact-map.json"
    request_path.write_text(analysis_request.model_dump_json(indent=2), encoding="utf-8")
    map_path.write_text(
        AnalysisArtifactMap(
            files={"artifact://elastic/observations": "elastic-observations.json"}
        ).model_dump_json(indent=2),
        encoding="utf-8",
    )

    with pytest.raises(AnalysisRunError, match="equilibrium structure reference"):
        run_analysis(request_path, map_path, tmp_path / "outputs")


def test_runner_rejects_changed_equilibrium_structure_hash(tmp_path: Path) -> None:
    observations = tmp_path / "elastic-observations.json"
    structure = tmp_path / "POSCAR"
    write_observations(observations)
    write_structure(structure)
    analysis_request = request(observations, structure_path=structure)
    request_path = tmp_path / "analysis-request.json"
    map_path = tmp_path / "artifact-map.json"
    request_path.write_text(analysis_request.model_dump_json(indent=2), encoding="utf-8")
    map_path.write_text(
        AnalysisArtifactMap(
            files={
                "artifact://elastic/observations": "elastic-observations.json",
                "artifact://elastic/equilibrium-structure": "POSCAR",
            }
        ).model_dump_json(indent=2),
        encoding="utf-8",
    )
    structure.write_text("changed", encoding="utf-8")

    with pytest.raises(AnalysisRunError, match="hash mismatch"):
        run_analysis(request_path, map_path, tmp_path / "outputs")


def test_runner_rejects_unparseable_equilibrium_structure(tmp_path: Path) -> None:
    observations = tmp_path / "elastic-observations.json"
    structure = tmp_path / "POSCAR"
    write_observations(observations)
    structure.write_text("not a structure", encoding="utf-8")
    analysis_request = request(observations, structure_path=structure)
    request_path = tmp_path / "analysis-request.json"
    map_path = tmp_path / "artifact-map.json"
    request_path.write_text(analysis_request.model_dump_json(indent=2), encoding="utf-8")
    map_path.write_text(
        AnalysisArtifactMap(
            files={
                "artifact://elastic/observations": "elastic-observations.json",
                "artifact://elastic/equilibrium-structure": "POSCAR",
            }
        ).model_dump_json(indent=2),
        encoding="utf-8",
    )

    with pytest.raises(AnalysisRunError, match="invalid equilibrium structure"):
        run_analysis(request_path, map_path, tmp_path / "outputs")


def cache_inputs(tmp_path: Path) -> tuple[Path, Path, Path]:
    observations = tmp_path / "elastic-observations.json"
    write_observations(observations)
    request_path = tmp_path / "analysis-request.json"
    request_path.write_text(request(observations).model_dump_json(), encoding="utf-8")
    map_path = tmp_path / "artifact-map.json"
    map_path.write_text(
        AnalysisArtifactMap(
            files={
                "artifact://elastic/observations": observations.name,
            }
        ).model_dump_json(),
        encoding="utf-8",
    )
    return request_path, map_path, tmp_path / "outputs"


def test_runner_reports_unassessed_pairs_without_a_verified_claim(tmp_path: Path) -> None:
    paths = cache_inputs(tmp_path)
    observations = tmp_path / "elastic-observations.json"
    rows = json.loads(observations.read_text(encoding="utf-8"))
    rows = [row for row in rows if max(row["engineering_strain"]) == 0.01]
    rows.append({"task_id": "zero", "engineering_strain": [0.0] * 6, "stress_GPa": [0.0] * 6})
    observations.write_text(json.dumps(rows), encoding="utf-8")
    paths[0].write_text(request(observations).model_dump_json(), encoding="utf-8")
    record = run_analysis(*paths)
    assert record.terminal_status is TerminalStatus.INCONCLUSIVE
    assert not record.claims
    assert record.statistics["elastic_fit"]["positive_negative_asymmetry"] is None
    assert run_analysis(*paths) == record


def test_unchanged_analysis_reuses_record_without_touching_outputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths = cache_inputs(tmp_path)
    first = run_analysis(*paths)
    mtimes = {
        path.name: path.stat().st_mtime_ns
        for path in paths[2].glob("*.*")
        if path.name != ".analysis.lock"
    }

    def unexpected(*args, **kwargs):
        pytest.fail("unchanged analysis must not fit again")

    monkeypatch.setattr("llm_materials.analysis.runner.analyze_elastic_tensor", unexpected)
    second = run_analysis(*paths)
    assert second == first
    assert {
        path.name: path.stat().st_mtime_ns
        for path in paths[2].glob("*.*")
        if path.name != ".analysis.lock"
    } == mtimes
    observations = tmp_path / "elastic-observations.json"
    observations.write_text("[]", encoding="utf-8")
    with pytest.raises(AnalysisRunError, match="hash mismatch"):
        run_analysis(*paths)


@pytest.mark.parametrize("change", ["parameters", "implementation", "input", "missing", "corrupt"])
def test_cache_invalidates_and_preserves_previous_bundle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    paths = cache_inputs(tmp_path)
    first = run_analysis(*paths)
    old_record = (paths[2] / "analysis-record.json").read_bytes()
    if change == "implementation":
        monkeypatch.setattr(
            "llm_materials.analysis.cache.analyzer_identity",
            lambda: {"source_hashes": {"elastic.py": "new-version"}},
        )
    elif change in {"parameters", "input"}:
        payload = json.loads(paths[0].read_text(encoding="utf-8"))
        if change == "parameters":
            payload["parameters"]["max_relative_fit_residual"] = 0.03
        else:
            observations = tmp_path / "elastic-observations.json"
            rows = json.loads(observations.read_text(encoding="utf-8"))
            for row in rows:
                row["stress_GPa"] = [value * 1.1 for value in row["stress_GPa"]]
            observations.write_text(json.dumps(rows), encoding="utf-8")
            payload["artifact_hashes"]["artifact://elastic/observations"] = sha256_file(
                observations
            )
        paths[0].write_text(json.dumps(payload), encoding="utf-8")
    elif change == "missing":
        (paths[2] / "elastic-stress-strain.svg").unlink()
    else:
        (paths[2] / "elastic-figure-data.json").write_text("{}", encoding="utf-8")
    second = run_analysis(*paths)
    assert second.content_hash != first.content_hash
    archived = list((paths[2] / "history").glob("*/analysis-record.json"))
    assert len(archived) == 1
    assert archived[0].read_bytes() == old_record
    assert (paths[2] / "elastic-stress-strain.svg").is_file()
    assert run_analysis(*paths) == second
