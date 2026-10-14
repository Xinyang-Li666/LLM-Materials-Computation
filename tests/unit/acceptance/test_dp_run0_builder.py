import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[3]
BUILDER = ROOT / "tests" / "e2e" / "slurm" / "build_dp_run0_review.py"


def write_poscar(path: Path) -> None:
    path.write_text(
        """Hf C O
1.0
2 0 0
0 2 0
0 0 4
Hf C O
1 1 1
Selective dynamics
Direct
0.0 0.0 0.0 F F F
0.5 0.5 0.5 T T T
0.25 0.25 0.75 T T T
""",
        encoding="utf-8",
    )


def write_contract(path: Path, *, include_oxygen: bool = True) -> None:
    elements = ["Ti", "Zr", "Hf", "V", "Nb", "Ta", "Cr", "Mo", "W", "B", "C", "N"]
    masses = {
        "Ti": "47.867",
        "Zr": "91.224",
        "Hf": "178.490",
        "V": "50.9415",
        "Nb": "92.90638",
        "Ta": "180.948",
        "Cr": "51.9961",
        "Mo": "95.94",
        "W": "183.84",
        "B": "10.81",
        "C": "12.011",
        "N": "14.007",
        "O": "15.999",
    }
    if include_oxygen:
        elements.append("O")
    else:
        masses.pop("O")
    path.write_text(
        json.dumps(
            {
                "model_ref": "server://tool/HEMC_R_c.pb",
                "model_sha256": "a" * 64,
                "type_map": elements,
                "masses": masses,
                "intended_use": "technical_run0_only",
            }
        ),
        encoding="utf-8",
    )


def test_builder_preserves_model_type_ids_and_writes_hashed_manifest(
    tmp_path: Path,
) -> None:
    structure = tmp_path / "POSCAR"
    contract = tmp_path / "model-contract.json"
    output = tmp_path / "review"
    write_poscar(structure)
    write_contract(contract)

    subprocess.run(
        [
            sys.executable,
            str(BUILDER),
            "--structure",
            str(structure),
            "--model-contract",
            str(contract),
            "--output-root",
            str(output),
        ],
        check=True,
    )

    data = (output / "structure.data").read_text(encoding="utf-8")
    lammps_input = (output / "in.run0.lammps").read_text(encoding="utf-8")
    potential = (output / "potential.mod").read_text(encoding="utf-8")
    manifest = json.loads((output / "preflight-manifest.json").read_text(encoding="utf-8"))
    source_copy = output / "structure.source.vasp"
    contract_copy = output / "model-contract.json"
    assert "3 atoms\n13 atom types" in data
    assert "1 3 0 0 0" in data
    assert "2 11 1 1 2" in data
    assert "3 13 0.5 0.5 3" in data
    assert "Masses" not in data
    assert "include potential.mod" in lammps_input
    assert "pair_style" not in lammps_input
    assert "mass            1 47.867" in potential
    assert "mass            3 178.490" in potential
    assert "mass            10 10.81" in potential
    assert "mass            13 15.999" in potential
    assert "pair_style      deepmd ../HEMC_R_c.pb" in potential
    assert "pair_coeff      * *" in potential
    assert "run 0" in lammps_input
    assert manifest["elements"] == ["Hf", "C", "O"]
    assert manifest["type_ids"] == {"C": 11, "Hf": 3, "O": 13}
    assert manifest["fixed_atom_ids"] == [1]
    assert source_copy.read_bytes() == structure.read_bytes()
    assert json.loads(contract_copy.read_text(encoding="utf-8")) == json.loads(
        contract.read_text(encoding="utf-8")
    )
    assert manifest["structure_source"] == "structure.source.vasp"
    assert manifest["model_contract"] == "model-contract.json"
    assert set(manifest["review_inputs_sha256"]) == {
        "model-contract.json",
        "structure.source.vasp",
    }
    assert set(manifest["generated_sha256"]) == {
        "in.run0.lammps",
        "potential.mod",
        "structure.data",
    }
    for generated_name in (
        "in.run0.lammps",
        "model-contract.json",
        "potential.mod",
        "preflight-manifest.json",
        "structure.data",
    ):
        assert b"\r\n" not in (output / generated_name).read_bytes()


def test_builder_rejects_structure_element_outside_model_contract(tmp_path: Path) -> None:
    structure = tmp_path / "POSCAR"
    contract = tmp_path / "model-contract.json"
    write_poscar(structure)
    write_contract(contract, include_oxygen=False)

    result = subprocess.run(
        [
            sys.executable,
            str(BUILDER),
            "--structure",
            str(structure),
            "--model-contract",
            str(contract),
            "--output-root",
            str(tmp_path / "review"),
        ],
        capture_output=True,
        text=True,
    )

    assert result.returncode != 0
    assert "outside model type_map: O" in result.stderr
