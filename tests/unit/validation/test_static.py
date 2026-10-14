from __future__ import annotations

import pytest
from llm_materials.validation.static import (
    DumpOutputContract,
    InputRecipeKind,
    StaticValidationRequest,
    validate_lammps_static,
)


def request(
    main: str, potential: str | None = None, **overrides: object
) -> StaticValidationRequest:
    files = {"in.lammps": main}
    if potential is not None:
        files["potential.mod"] = potential
    data: dict[str, object] = {
        "entrypoint": "in.lammps",
        "files": files,
        "expected_lammps_type_ids": {"Hf": 1, "C": 2},
        "allowed_external_paths": ("../HEMC_R_c.pb",),
    }
    data.update(overrides)
    return StaticValidationRequest.model_validate(data)


def valid_main() -> str:
    return """units metal
dimension 3
boundary p p p
atom_style atomic
read_data structure.data
include potential.mod
variable strain equal 0.01
variable delta equal v_strain*lx
change_box all x delta 0 ${delta} remap units box
restart 5000 restart.1 restart.2
thermo 100
thermo_style custom step temp pe press pxx pyy pzz pxy pxz pyz vol
dump trajectory all custom 200 trajectory.lammpstrj id type xu yu zu vx vy vz
dump_modify trajectory sort id
run 0 post no
write_restart final.restart
"""


def valid_potential() -> str:
    return """mass 1 178.49
mass 2 12.011
pair_style deepmd ../HEMC_R_c.pb
pair_coeff * *
"""


def error_codes(report: object) -> set[str]:
    return {issue.code for issue in report.issues if issue.severity == "error"}  # type: ignore[attr-defined]


def test_valid_input_inlines_include_and_allows_preflight() -> None:
    report = validate_lammps_static(request(valid_main(), valid_potential()))

    assert report.can_generate_preflight is True
    assert not error_codes(report)
    assert report.command_count == 19
    assert any(issue.severity == "info" for issue in report.issues)


def test_undefined_variable_is_reported_with_source_location() -> None:
    main = valid_main().replace("variable delta equal v_strain*lx\n", "")
    report = validate_lammps_static(request(main, valid_potential()))

    issue = next(issue for issue in report.issues if issue.code == "UNDEFINED_VARIABLE")
    assert issue.file == "in.lammps"
    assert issue.line == 8
    assert "delta" in issue.message
    assert report.can_generate_preflight is False
    assert report.model_dump()["can_generate_preflight"] is False


def test_command_order_and_units_are_parsed() -> None:
    main = (
        valid_main()
        .replace("units metal\n", "")
        .replace("read_data structure.data", "read_data structure.data\nunits lj")
    )
    report = validate_lammps_static(request(main, valid_potential()))

    assert {"COMMAND_ORDER", "INVALID_UNITS"} <= error_codes(report)


@pytest.mark.parametrize(
    ("potential", "code"),
    [
        (valid_potential().replace("mass 2 12.011\n", ""), "TYPE_MAP_MISMATCH"),
        (valid_potential().replace("mass 2 12.011", "mass 1 12.011"), "DUPLICATE_MASS"),
    ],
)
def test_type_mapping_errors_are_rejected(potential: str, code: str) -> None:
    report = validate_lammps_static(request(valid_main(), potential))

    assert code in error_codes(report)


def test_overlapping_integrating_fixes_are_rejected() -> None:
    main = valid_main().replace(
        "run 0 post no",
        "fix integrate all nve\nfix thermostat all nvt temp 300 300 0.1\nrun 10",
    )
    report = validate_lammps_static(request(main, valid_potential()))

    assert "CONFLICTING_ENSEMBLES" in error_codes(report)


@pytest.mark.parametrize(
    "unsafe_command",
    [
        "include ../outside.mod",
        "read_data /tmp/structure.data",
        "dump bad all custom 10 ../../escape.dump id type x y z",
    ],
)
def test_path_escape_is_rejected(unsafe_command: str) -> None:
    main = valid_main().replace("read_data structure.data", unsafe_command)
    report = validate_lammps_static(request(main, valid_potential()))

    assert "PATH_ESCAPE" in error_codes(report)


def test_model_read_allowlist_cannot_authorize_an_output_escape() -> None:
    main = valid_main().replace("trajectory.lammpstrj", "../HEMC_R_c.pb")
    report = validate_lammps_static(request(main, valid_potential()))

    assert "PATH_ESCAPE" in error_codes(report)


def test_unapproved_shell_command_is_rejected_and_exact_approval_warns() -> None:
    main = valid_main().replace("run 0 post no", "shell mkdir outputs\nrun 0 post no")

    rejected = validate_lammps_static(request(main, valid_potential()))
    approved = validate_lammps_static(
        request(main, valid_potential(), allowed_shell_commands=("mkdir outputs",))
    )

    assert "UNAPPROVED_SHELL" in error_codes(rejected)
    assert approved.can_generate_preflight is True
    assert any(
        issue.code == "APPROVED_SHELL" and issue.severity == "warning" for issue in approved.issues
    )


def test_dump_sampling_and_fields_must_match_analysis_contract() -> None:
    contract = DumpOutputContract(
        dump_id="trajectory",
        path="trajectory.lammpstrj",
        sample_every=100,
        required_fields=("id", "type", "xu", "yu", "zu", "ix"),
    )
    report = validate_lammps_static(
        request(valid_main(), valid_potential(), dump_contracts=(contract,))
    )

    assert {"SAMPLING_INTERVAL_MISMATCH", "MISSING_DUMP_FIELDS"} <= error_codes(report)


def test_elastic_deformed_recipe_forbids_box_relax_after_strain() -> None:
    main = valid_main().replace(
        "run 0 post no", "fix relax all box/relax aniso 0\nminimize 0 1e-8 100 1000"
    )
    report = validate_lammps_static(
        request(
            main,
            valid_potential(),
            recipe_kind=InputRecipeKind.ELASTIC_DEFORMED,
        )
    )

    assert "ELASTIC_CELL_RELAXATION" in error_codes(report)


def test_diffusion_production_rejects_barostat_and_requires_fixed_cell_integrator() -> None:
    main = valid_main().replace(
        "run 0 post no",
        "fix baro all npt temp 900 900 0.1 iso 0 0 1\nrun 0 post no",
    )
    report = validate_lammps_static(
        request(main, valid_potential(), recipe_kind=InputRecipeKind.DIFFUSION_PRODUCTION)
    )
    assert "DIFFUSION_VARIABLE_CELL" in error_codes(report)


def test_box_conversion_after_dump_is_a_command_order_error() -> None:
    main = valid_main().replace(
        "dump_modify trajectory sort id",
        "dump_modify trajectory sort id\nchange_box all triclinic",
    )
    report = validate_lammps_static(request(main, valid_potential()))

    assert "COMMAND_ORDER" in error_codes(report)
