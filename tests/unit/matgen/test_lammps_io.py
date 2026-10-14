from pathlib import Path

import numpy as np
import pytest
from llm_materials.matgen.adapter import MatGenAdapter
from llm_materials.matgen.lammps_io import read_lammps_structure, validate_lammps_export
from llm_materials.matgen.models import StructureRequest
from llm_matgen.generators.models import OutputFormat
from llm_matgen.io.exporters import ExportOptions, StructureExporter
from pymatgen.core import Lattice, Structure
from pymatgen.io.lammps.data import LammpsData


def exported(tmp_path: Path):
    source = Structure(Lattice.hexagonal(3.2, 5.2), ["Mg", "Mg"],
                       [[0, 0, 0], [1 / 3, 2 / 3, 0.5]])
    mapping = {1: "Al", 2: "Cu", 3: "Mg"}
    artifact = StructureExporter().export_structure(source, "hexagonal", ExportOptions(
        formats=[OutputFormat.LAMMPS_DATA], output_dir=tmp_path,
        lammps_atom_style="atomic", lammps_type_map=mapping,
    )).artifacts[0]
    return source, mapping, artifact.path


def test_standard_reader_preserves_tilt_and_sparse_occupied_types(tmp_path: Path):
    source, mapping, path = exported(tmp_path)
    restored = read_lammps_structure(path, type_map=mapping)
    assert restored.lattice.gamma == pytest.approx(120)
    np.testing.assert_allclose(restored.lattice.metric_tensor, source.lattice.metric_tensor,
                               atol=1e-10)
    assert restored.species == source.species
    assert validate_lammps_export(path, source, type_map=mapping)


def test_reader_does_not_guess_atomic_numbers(tmp_path: Path):
    _, _, path = exported(tmp_path)
    with pytest.raises(ValueError, match="missing occupied"):
        read_lammps_structure(path, type_map={1: "Al"})


@pytest.mark.parametrize("mapped", [True, False])
def test_generation_data_input_uses_standard_mapped_source(tmp_path: Path, mapped: bool):
    source, mapping, path = exported(tmp_path)
    request = StructureRequest(
        request_id="mapped-vacancy", generator="vacancy", input_refs=[path.name],
        parameters={"target_elements": ["Mg"], "counts": [1], "variants_per_count": 1},
        formats={"poscar", "lammps-data"}, seed=7, max_structures=2, max_atoms=100,
        viewer=False, lammps_type_map=mapping if mapped else None,
    )
    adapter = MatGenAdapter(tmp_path)
    if not mapped:
        with pytest.raises(ValueError, match="explicit positive integer"):
            adapter.generate(request)
        return
    generated = adapter.generate(request)
    for artifact in generated:
        restored = adapter.read_structure(artifact)
        assert restored.lattice.gamma == pytest.approx(source.lattice.gamma)
        assert restored.composition.get_el_amt_dict() == {"Mg": 1.0}
        if artifact.format.value == "lammps-data":
            assert artifact.metadata["type_map"] == {str(k): v for k, v in mapping.items()}
            assert "triclinic_cell" in artifact.metadata["validated_capabilities"]
            assert "lattice_metric" in artifact.metadata["round_trip_checks"]


def test_round_trip_rejects_lost_tilt_even_when_volume_is_unchanged(tmp_path: Path):
    source, mapping, path = exported(tmp_path)
    data = LammpsData.from_file(path, atom_style="atomic")
    data.box.tilt = None
    data.write_file(path, distance=12)
    restored = read_lammps_structure(path, type_map=mapping, atom_style="atomic")
    assert restored.volume == pytest.approx(source.volume)
    with pytest.raises(ValueError, match="lattice metric"):
        validate_lammps_export(path, source, type_map=mapping, atom_style="atomic")


@pytest.mark.parametrize("damage", ["mass", "type", "position"])
def test_round_trip_checks_content_not_only_headers(tmp_path: Path, damage: str):
    source, mapping, path = exported(tmp_path)
    data = LammpsData.from_file(path, atom_style="atomic")
    if damage == "mass":
        data.masses.loc[1, "mass"] = 1.0  # even an unused model type must match
    elif damage == "type":
        data.atoms.loc[1, "type"] = 1
    else:
        data.atoms.loc[1, "x"] += 0.2
    data.write_file(path, distance=12)
    with pytest.raises(ValueError, match="mass|identities|coordinates"):
        validate_lammps_export(path, source, type_map=mapping, atom_style="atomic")
