import re
from pathlib import Path

import pytest
from llm_materials.config.components import (
    ExternalComponentBinding,
    assess_llm_matgen_lammps_export,
)
from llm_materials.matgen.adapter import MatGenAdapter
from llm_materials.matgen.models import (
    RevisionImportRequest,
    StructureFormat,
    StructureRequest,
)

pytest.importorskip("pymatgen")

POSCAR = """Al fcc
1.0
4.05 0.0 0.0
0.0 4.05 0.0
0.0 0.0 4.05
Al
4
Direct
0.0 0.0 0.0
0.0 0.5 0.5
0.5 0.0 0.5
0.5 0.5 0.0
"""


def request(request_id: str) -> StructureRequest:
    return StructureRequest(
        request_id=request_id,
        generator="vacancy",
        input_refs=["inputs/POSCAR"],
        parameters={"target_elements": ["Al"], "counts": [1], "variants_per_count": 1},
        formats={"poscar", "cif", "lammps-data"},
        seed=7,
        max_structures=2,
        max_atoms=100,
        viewer=True,
    )


def test_real_python_api_generation_check_and_export_are_traceable(tmp_path: Path) -> None:
    input_dir = tmp_path / "inputs"
    input_dir.mkdir()
    (input_dir / "POSCAR").write_text(POSCAR, encoding="utf-8")
    adapter = MatGenAdapter(tmp_path)

    first = adapter.generate(request("vacancy-1"))
    second = adapter.generate(request("vacancy-2"))

    assert {artifact.format for artifact in first} == set(StructureFormat)
    assert {artifact.structure_hash for artifact in first} == {
        artifact.structure_hash for artifact in second
    }
    assert {artifact.structure_ref for artifact in first}.isdisjoint(
        artifact.structure_ref for artifact in second
    )
    assert {artifact.manifest_ref for artifact in first}.isdisjoint(
        artifact.manifest_ref for artifact in second
    )
    assert all(artifact.manifest_ref for artifact in first)
    assert all(artifact.viewer_ref for artifact in first)
    assert all(not Path(artifact.structure_ref).is_absolute() for artifact in first)

    report = adapter.check(first[0])
    assert report.can_export
    assert report.atom_count == 3

    exported = adapter.export(first[0], {StructureFormat.POSCAR})
    assert len(exported) == 1
    assert exported[0].format is StructureFormat.POSCAR
    assert len(exported[0].sha256) == 64


def test_lammps_data_is_explicitly_structure_only(tmp_path: Path) -> None:
    input_dir = tmp_path / "inputs"
    input_dir.mkdir()
    (input_dir / "POSCAR").write_text(POSCAR, encoding="utf-8")

    artifacts = MatGenAdapter(tmp_path).generate(request("vacancy-lammps"))
    lammps = next(item for item in artifacts if item.format is StructureFormat.LAMMPS_DATA)

    assert any("does not include a potential" in warning for warning in lammps.warnings)
    assert lammps.metadata["contains_force_field"] is False


def test_direct_generation_data_has_full_round_trip_validation(tmp_path: Path) -> None:
    input_dir = tmp_path / "inputs"
    input_dir.mkdir()
    (input_dir / "POSCAR").write_text(POSCAR, encoding="utf-8")
    adapter = MatGenAdapter(tmp_path)
    requested = request("vacancy-direct-map").model_copy(update={
        "lammps_type_map": {1: "Al", 2: "Mg", 3: "Cu"},
    })

    outcome = adapter.generate_detailed(requested)

    assert outcome.ok and outcome.state == "completed"
    assert outcome.success_count == 1 and outcome.failure_count == 0
    data = next(item for item in outcome.artifacts if item.format is StructureFormat.LAMMPS_DATA)
    assert data.metadata["type_map"] == {"1": "Al", "2": "Mg", "3": "Cu"}
    assert data.metadata["round_trip_checks"] == [
        "lattice_metric", "periodic_coordinates", "atom_types", "full_mass_table"
    ]
    assert "explicit_full_type_map" in data.metadata["validated_capabilities"]
    assert re.search(r"\b3\s+atom types", (tmp_path / data.structure_ref).read_text())


def test_detailed_generation_does_not_hide_validation_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    input_dir = tmp_path / "inputs"
    input_dir.mkdir()
    (input_dir / "POSCAR").write_text(POSCAR, encoding="utf-8")
    adapter = MatGenAdapter(tmp_path)

    def reject_data(*args: object, **kwargs: object) -> dict[str, object]:
        raise ValueError("damaged geometry")

    monkeypatch.setattr(adapter, "_verified_lammps_metadata", reject_data)
    outcome = adapter.generate_detailed(request("vacancy-invalid-data"))

    assert outcome.state == "partial" and not outcome.ok
    assert outcome.success_count == 0 and outcome.failure_count == 1
    assert any("damaged geometry" in error for error in outcome.errors)
    assert all(item.format is not StructureFormat.LAMMPS_DATA for item in outcome.artifacts)
    with pytest.raises(ValueError, match="damaged geometry"):
        adapter.generate(request("vacancy-invalid-data-list"))


def test_detailed_generation_reports_upstream_run_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_matgen.services.generation import GenerationService

    input_dir = tmp_path / "inputs"
    input_dir.mkdir()
    (input_dir / "POSCAR").write_text(POSCAR, encoding="utf-8")
    original_run = GenerationService.run

    def run_with_partial_error(self: GenerationService, request: object):
        result = original_run(self, request)
        result.runs[0].errors.append("export of another candidate failed")
        result.runs[0].ok = False
        return result

    monkeypatch.setattr(GenerationService, "run", run_with_partial_error)
    outcome = MatGenAdapter(tmp_path).generate_detailed(request("vacancy-run-error"))

    assert outcome.state == "partial" and not outcome.ok
    assert outcome.artifacts
    assert any("export of another candidate failed" in error for error in outcome.errors)


def test_export_lammps_forwards_full_model_type_map(tmp_path: Path) -> None:
    input_dir = tmp_path / "inputs"
    input_dir.mkdir()
    (input_dir / "POSCAR").write_text(POSCAR, encoding="utf-8")
    adapter = MatGenAdapter(tmp_path)
    source = next(
        item
        for item in adapter.generate(request("vacancy-explicit-map"))
        if item.format is StructureFormat.POSCAR
    )

    exported = adapter.export(
        source,
        {StructureFormat.LAMMPS_DATA},
        lammps_type_map={1: "Al", 2: "Mg", 3: "Cu"},
    )

    assert exported[0].metadata["type_map"] == {
        "1": "Al", "2": "Mg", "3": "Cu"
    }
    assert "explicit_full_type_map" in exported[0].metadata["validated_capabilities"]
    assert re.search(
        r"\b3\s+atom types",
        (tmp_path / exported[0].ref).read_text(encoding="utf-8"),
    )


def test_bound_export_can_promote_api_capability_to_instance_ready(
    tmp_path: Path,
) -> None:
    input_dir = tmp_path / "inputs"
    input_dir.mkdir()
    (input_dir / "POSCAR").write_text(POSCAR, encoding="utf-8")
    package_root = Path(__file__).parents[3] / "packages" / "llm_matgen"
    binding = ExternalComponentBinding(
        name="llm-matgen",
        root=package_root,
        version="0.2.0",
        capabilities=("structure_generation", "structure_validation"),
    )
    adapter = MatGenAdapter(tmp_path, external_binding=binding)
    source = next(
        item
        for item in adapter.generate(request("vacancy-instance-evidence"))
        if item.format is StructureFormat.POSCAR
    )
    artifact = adapter.export(
        source,
        {StructureFormat.LAMMPS_DATA},
        lammps_type_map={1: "Al", 2: "Mg", 3: "Cu"},
    )[0]

    finding = assess_llm_matgen_lammps_export(
        binding,
        required_features=("explicit_full_type_map",),
        validated_export=artifact,
    )[0]

    assert finding.status == "ready"
    assert finding.validation_level == "instance"
    assert artifact.sha256 in finding.evidence_refs[-1]


def test_export_does_not_silently_use_a_different_matgen_checkout(
    tmp_path: Path,
) -> None:
    input_dir = tmp_path / "inputs"
    input_dir.mkdir()
    (input_dir / "POSCAR").write_text(POSCAR, encoding="utf-8")
    source = next(
        item
        for item in MatGenAdapter(tmp_path).generate(request("vacancy-binding-check"))
        if item.format is StructureFormat.POSCAR
    )
    external_root = tmp_path / "other-matgen"
    external_root.mkdir()
    binding = ExternalComponentBinding(
        name="llm-matgen",
        root=external_root,
        version="0.2.0",
        capabilities=("structure_generation", "structure_validation"),
    )

    with pytest.raises(RuntimeError, match="CAPABILITY_UNAVAILABLE"):
        MatGenAdapter(tmp_path, external_binding=binding).export(
            source, {StructureFormat.LAMMPS_DATA}, lammps_type_map={1: "Al"}
        )


def test_revision_v2_import_preserves_parent_and_child_hashes(tmp_path: Path) -> None:
    from llm_matgen.io.readers import read_structure
    from llm_matgen.utils.structure import structure_sha256
    from pymatgen.io.vasp import Poscar

    inputs = tmp_path / "inputs"
    inputs.mkdir()
    parent_path = inputs / "parent.POSCAR"
    child_path = inputs / "child.POSCAR"
    sidecar_path = inputs / "revision.json"
    parent_path.write_text(POSCAR, encoding="utf-8")
    parent = read_structure(parent_path)
    child = parent.copy()
    old_coords = tuple(float(value) for value in parent.frac_coords[0])
    child.translate_sites([0], [0.01, 0.0, 0.0], frac_coords=True, to_unit_cell=False)
    new_coords = tuple(float(value) for value in child.frac_coords[0])
    Poscar(child).write_file(child_path)
    sidecar_path.write_text(
        "{\n"
        '  "version": 2,\n'
        f'  "parent_hash": "{structure_sha256(parent)}",\n'
        f'  "child_hash": "{structure_sha256(child)}",\n'
        '  "changes": [{\n'
        '    "atom_index": 0,\n'
        f'    "old_frac_coords": {list(old_coords)},\n'
        f'    "new_frac_coords": {list(new_coords)}\n'
        "  }],\n"
        '  "reason": "manual geometry correction"\n'
        "}\n",
        encoding="utf-8",
    )

    imported = MatGenAdapter(tmp_path).import_revision(
        RevisionImportRequest(
            parent_ref="inputs/parent.POSCAR",
            child_ref="inputs/child.POSCAR",
            sidecar_ref="inputs/revision.json",
            output_root="artifacts/revisions",
        )
    )

    assert imported.version == 2
    assert imported.parent_hash == structure_sha256(parent)
    assert imported.child_hash == structure_sha256(child)
    assert not Path(imported.ref).is_absolute()
    assert len(imported.manifest_hash) == 64
