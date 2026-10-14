import re
from pathlib import Path

import pytest
from pymatgen.core import Lattice, Structure


def test_export_lammps_supports_triclinic_cells(tmp_path: Path) -> None:
    from llm_matgen.generators.models import OutputFormat
    from llm_matgen.io.exporters import ExportOptions, StructureExporter

    triclinic = Structure(
        Lattice.from_parameters(4, 5, 6, 80, 90, 100),
        ["Hf", "O", "O"],
        [[0, 0, 0], [0.25, 0.25, 0.25], [0.75, 0.75, 0.75]],
    )
    result = StructureExporter().export_structure(
        triclinic,
        "triclinic",
        ExportOptions(
            formats=[OutputFormat.LAMMPS_DATA],
            output_dir=tmp_path,
            lammps_atom_style="atomic",
        ),
    )

    text = result.artifacts[0].path.read_text(encoding="utf-8")
    assert "xy xz yz" in text
    assert result.artifacts[0].metadata["cell_kind"] == "triclinic"


def test_export_lammps_respects_explicit_deepmd_type_map(tmp_path: Path) -> None:
    from llm_matgen.generators.models import OutputFormat
    from llm_matgen.io.exporters import ExportOptions, StructureExporter

    structure = Structure(
        Lattice.cubic(5.0),
        ["Hf", "O", "O"],
        [[0, 0, 0], [0.25, 0.25, 0.25], [0.75, 0.75, 0.75]],
    )
    type_map = {
        1: "Ti",
        2: "Zr",
        3: "Hf",
        4: "V",
        5: "Nb",
        6: "Ta",
        7: "Cr",
        8: "Mo",
        9: "W",
        10: "B",
        11: "C",
        12: "N",
        13: "O",
    }
    result = StructureExporter().export_structure(
        structure,
        "hemc-map",
        ExportOptions(
            formats=[OutputFormat.LAMMPS_DATA],
            output_dir=tmp_path,
            lammps_atom_style="atomic",
            lammps_type_map=type_map,
        ),
    )

    artifact = result.artifacts[0]
    text = artifact.path.read_text(encoding="utf-8")
    assert re.search(r"13\s+atom types", text)
    assert artifact.metadata["type_map"] == {
        str(key): value for key, value in type_map.items()
    }
    atom_lines = text.split("Atoms # atomic", 1)[1].strip().splitlines()
    assert [int(line.split()[1]) for line in atom_lines] == [3, 13, 13]


def test_export_lammps_rejects_incomplete_explicit_type_map(tmp_path: Path) -> None:
    from llm_matgen.generators.models import OutputFormat
    from llm_matgen.io.exporters import ExportOptions, StructureExporter

    structure = Structure(
        Lattice.cubic(5.0),
        ["Hf", "O"],
        [[0, 0, 0], [0.5, 0.5, 0.5]],
    )
    with pytest.raises(ValueError, match="missing structure elements"):
        StructureExporter().export_structure(
            structure,
            "missing-map-element",
            ExportOptions(
                formats=[OutputFormat.LAMMPS_DATA],
                output_dir=tmp_path,
                lammps_type_map={1: "Hf"},
            ),
        )
