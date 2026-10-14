"""Build a review-only DeepMD/LAMMPS run-0 package without submitting it."""

import argparse
import hashlib
import json
import math
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast


@dataclass(frozen=True)
class Poscar:
    comment: str
    lengths: tuple[float, float, float]
    symbols: list[str]
    counts: list[int]
    fractional: list[tuple[float, float, float]]
    fixed_atom_ids: list[int]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_text_lf(path: Path, content: str) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(content)


def parse_poscar(path: Path) -> Poscar:
    lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
    if len(lines) < 9:
        raise ValueError("POSCAR is incomplete")
    scale = float(lines[1])
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("POSCAR requires a positive finite scale")
    lattice = [
        tuple(float(value) * scale for value in lines[index].split()[:3])
        for index in range(2, 5)
    ]
    if any(len(vector) != 3 for vector in lattice):
        raise ValueError("POSCAR lattice must contain three vectors")
    off_diagonal = [
        lattice[row][column]
        for row in range(3)
        for column in range(3)
        if row != column
    ]
    if any(abs(value) > 1e-8 for value in off_diagonal):
        raise ValueError("run-0 review builder currently requires an orthogonal cell")
    lengths = (lattice[0][0], lattice[1][1], lattice[2][2])
    if any(not math.isfinite(value) or value <= 0 for value in lengths):
        raise ValueError("POSCAR cell lengths must be positive and finite")
    symbols = lines[5].split()
    counts = [int(value) for value in lines[6].split()]
    if not symbols or len(symbols) != len(counts) or any(value < 1 for value in counts):
        raise ValueError("POSCAR element and count rows are inconsistent")
    cursor = 7
    selective = lines[cursor].lower().startswith("s")
    if selective:
        cursor += 1
    if not lines[cursor].lower().startswith("d"):
        raise ValueError("run-0 review builder requires Direct coordinates")
    cursor += 1
    atom_count = sum(counts)
    coordinate_lines = lines[cursor : cursor + atom_count]
    if len(coordinate_lines) != atom_count:
        raise ValueError("POSCAR coordinate count is incomplete")
    fractional: list[tuple[float, float, float]] = []
    fixed_atom_ids: list[int] = []
    for atom_id, line in enumerate(coordinate_lines, start=1):
        fields = line.split()
        if len(fields) < 3:
            raise ValueError("POSCAR coordinate row is incomplete")
        coords = tuple(float(value) % 1.0 for value in fields[:3])
        if len(coords) != 3 or any(not math.isfinite(value) for value in coords):
            raise ValueError("POSCAR contains a non-finite coordinate")
        fractional.append(coords)
        fully_fixed = len(fields) >= 6 and all(
            flag.lower().startswith("f") for flag in fields[3:6]
        )
        if selective and fully_fixed:
            fixed_atom_ids.append(atom_id)
    return Poscar(
        comment=lines[0],
        lengths=lengths,
        symbols=symbols,
        counts=counts,
        fractional=fractional,
        fixed_atom_ids=fixed_atom_ids,
    )


def load_contract(path: Path) -> dict[str, Any]:
    contract = cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))
    required = {"model_ref", "model_sha256", "type_map", "masses", "intended_use"}
    if set(contract) != required:
        raise ValueError("model contract fields do not match the review schema")
    if (
        not isinstance(contract["model_sha256"], str)
        or len(contract["model_sha256"]) != 64
        or any(character not in "0123456789abcdef" for character in contract["model_sha256"])
    ):
        raise ValueError("model_sha256 must be lowercase SHA256")
    type_map = contract["type_map"]
    if not isinstance(type_map, list) or not type_map or len(type_map) != len(set(type_map)):
        raise ValueError("type_map must be a non-empty unique list")
    if set(contract["masses"]) != set(type_map):
        raise ValueError("masses must cover every type_map element exactly")
    for symbol, mass in contract["masses"].items():
        try:
            numeric_mass = float(mass)
        except (TypeError, ValueError) as error:
            raise ValueError(f"mass for {symbol} must be numeric") from error
        if not math.isfinite(numeric_mass) or numeric_mass <= 0:
            raise ValueError(f"mass for {symbol} must be positive and finite")
    if contract["intended_use"] != "technical_run0_only":
        raise ValueError("review package must be restricted to technical_run0_only")
    return contract


def atom_symbols(structure: Poscar) -> list[str]:
    return [
        symbol
        for symbol, count in zip(structure.symbols, structure.counts, strict=True)
        for _ in range(count)
    ]


def write_data(path: Path, structure: Poscar, contract: dict[str, Any]) -> dict[str, int]:
    type_map = list(contract["type_map"])
    type_ids = {symbol: index for index, symbol in enumerate(type_map, start=1)}
    missing = [symbol for symbol in structure.symbols if symbol not in type_ids]
    if missing:
        raise ValueError(f"structure element outside model type_map: {', '.join(missing)}")
    atom_count = sum(structure.counts)
    xhi, yhi, zhi = structure.lengths
    lines = [
        "LLM-Materials review-only run-0 structure",
        "",
        f"{atom_count} atoms",
        f"{len(type_map)} atom types",
        "",
        f"0 {xhi:g} xlo xhi",
        f"0 {yhi:g} ylo yhi",
        f"0 {zhi:g} zlo zhi",
        "",
    ]
    lines.extend(["", "Atoms # atomic", ""])
    for atom_id, (symbol, fractional) in enumerate(
        zip(atom_symbols(structure), structure.fractional, strict=True), start=1
    ):
        cartesian = tuple(
            fractional[index] * structure.lengths[index] for index in range(3)
        )
        lines.append(
            f"{atom_id} {type_ids[symbol]} "
            + " ".join(f"{value:g}" for value in cartesian)
        )
    write_text_lf(path, "\n".join(lines) + "\n")
    return {symbol: type_ids[symbol] for symbol in structure.symbols}


def write_potential(path: Path, contract: dict[str, Any]) -> None:
    model_name = str(contract["model_ref"]).rsplit("/", maxsplit=1)[-1]
    if not re.fullmatch(r"[A-Za-z0-9._-]+", model_name):
        raise ValueError("model_ref must end with a safe model filename")
    lines = [
        f"mass            {index} {contract['masses'][symbol]}"
        for index, symbol in enumerate(contract["type_map"], start=1)
    ]
    lines.extend(
        [
            "",
            f"pair_style      deepmd ../{model_name}",
            "pair_coeff      * *",
        ]
    )
    write_text_lf(path, "\n".join(lines) + "\n")


def write_input(path: Path, fixed_atom_ids: list[int]) -> None:
    fixed = " ".join(str(value) for value in fixed_atom_ids) or "none"
    dump_fields = (
        "id type x y z fx fy fz c_eatom "
        "c_virial[1] c_virial[2] c_virial[3] "
        "c_virial[4] c_virial[5] c_virial[6]"
    )
    lines = [
        "# Review-only technical preflight; no time integration.",
        f"# Original POSCAR fully-fixed atom IDs: {fixed}",
        "units metal",
        "dimension 3",
        "boundary p p p",
        "atom_style atomic",
        "read_data structure.data",
        "include potential.mod",
        "neighbor 2.0 bin",
        "neigh_modify every 1 delay 0 check yes",
        "compute eatom all pe/atom",
        "compute virial all centroid/stress/atom NULL virial",
        "thermo 1",
        "thermo_style custom step atoms temp pe etotal press pxx pyy pzz pxy pxz pyz",
        f"dump preflight all custom 1 run0.dump {dump_fields}",
        "dump_modify preflight sort id",
        "run 0",
    ]
    write_text_lf(path, "\n".join(lines) + "\n")


def build(structure_path: Path, contract_path: Path, output_root: Path) -> None:
    structure = parse_poscar(structure_path)
    contract = load_contract(contract_path)
    output_root.mkdir(parents=True, exist_ok=False)
    data_path = output_root / "structure.data"
    input_path = output_root / "in.run0.lammps"
    potential_path = output_root / "potential.mod"
    source_copy_path = output_root / "structure.source.vasp"
    contract_copy_path = output_root / "model-contract.json"
    try:
        shutil.copy2(structure_path, source_copy_path)
        shutil.copy2(contract_path, contract_copy_path)
        type_ids = write_data(data_path, structure, contract)
        write_potential(potential_path, contract)
        write_input(input_path, structure.fixed_atom_ids)
    except Exception:
        source_copy_path.unlink(missing_ok=True)
        contract_copy_path.unlink(missing_ok=True)
        data_path.unlink(missing_ok=True)
        input_path.unlink(missing_ok=True)
        potential_path.unlink(missing_ok=True)
        output_root.rmdir()
        raise
    manifest = {
        "status": "awaiting_user_submission_approval",
        "intended_use": contract["intended_use"],
        "structure_source": source_copy_path.name,
        "structure_sha256": sha256(structure_path),
        "model_contract": contract_copy_path.name,
        "model_ref": contract["model_ref"],
        "model_sha256": contract["model_sha256"],
        "type_map": contract["type_map"],
        "elements": structure.symbols,
        "type_ids": type_ids,
        "atom_count": sum(structure.counts),
        "fixed_atom_ids": structure.fixed_atom_ids,
        "review_inputs_sha256": {
            source_copy_path.name: sha256(source_copy_path),
            contract_copy_path.name: sha256(contract_copy_path),
        },
        "generated_sha256": {
            data_path.name: sha256(data_path),
            input_path.name: sha256(input_path),
            potential_path.name: sha256(potential_path),
        },
        "expected_outputs": ["log.lammps", "run0.dump", "stdout.log", "stderr.log"],
        "resource_request": {
            "partition": "ty_normal",
            "nodes": 1,
            "tasks_per_node": 1,
            "cpu_per_task": 8,
            "dcu": 1,
            "walltime_minutes": 5,
        },
    }
    write_text_lf(
        output_root / "preflight-manifest.json",
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--structure", type=Path, required=True)
    parser.add_argument("--model-contract", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args()
    build(args.structure, args.model_contract, args.output_root)


if __name__ == "__main__":
    main()
