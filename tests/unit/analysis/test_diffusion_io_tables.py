from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from llm_materials.analysis.diffusion_io import (
    DiffusionThermoSample,
    qualify_production_outputs,
    read_lammps_cell_history,
    read_lammps_production_thermo,
)
from llm_materials.recipes.diffusion import DiffusionParameters, DiffusionProtocol

CELL_HEADER = (
    "# TimeStep v_box_lx v_box_ly v_box_lz v_box_xy v_box_xz v_box_yz "
    "v_box_xlo v_box_ylo v_box_zlo v_cell_temp v_cell_press v_cell_vol"
)


def test_cell_history_parser_preserves_triclinic_geometry_and_converts_bar_to_gpa(
    tmp_path: Path,
) -> None:
    path = tmp_path / "cell-history.dat"
    path.write_text(
        "# Time-averaged data for fix cellhistory\n"
        f"{CELL_HEADER}\n"
        "100 10 11 12 1 0.5 0.25 0 0 0 900 10000 1320\n"
        "200 10 11 12 1 0.5 0.25 0 0 0 900 0 1320\n",
        encoding="utf-8",
    )

    samples = read_lammps_cell_history(path)

    assert samples[0].cell == ((10, 0, 0), (1, 11, 0), (0.5, 0.25, 12))
    assert samples[0].pressure_GPa == pytest.approx(1.0)
    assert samples[1].pressure_GPa == 0.0


def test_cell_history_parser_rejects_bad_header_duplicate_time_and_partial_row(
    tmp_path: Path,
) -> None:
    path = tmp_path / "cell-history.dat"
    path.write_text(f"{CELL_HEADER}\n100 10 11 12\n", encoding="utf-8")
    with pytest.raises(ValueError, match="truncated"):
        read_lammps_cell_history(path)
    path.write_text(
        f"{CELL_HEADER}\n100 10 11 12 1 0.5 0.25 0 0 0 900 0 1320\n"
        "100 10 11 12 1 0.5 0.25 0 0 0 900 0 1320\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="strictly increasing"):
        read_lammps_cell_history(path)


def test_production_thermo_parser_checks_columns_and_keeps_energy_components(
    tmp_path: Path,
) -> None:
    path = tmp_path / "production-thermo.dat"
    path.write_text(
        "# Time-averaged data for fix productionstats\n"
        "# TimeStep v_production_temp v_production_press v_production_pe "
        "v_production_ke v_production_energy v_production_vol\n"
        "100 900 0 -1 -2 -3 1000\n"
        "200 901 10 -1.1 -1.9 -3 1000\n",
        encoding="utf-8",
    )
    samples = read_lammps_production_thermo(path)
    assert samples[0].total_energy_eV == -3
    assert samples[1].pressure_GPa == pytest.approx(0.001)


def test_production_qualification_uses_pressure_energy_and_cell_evidence() -> None:
    parameters = DiffusionParameters.model_validate(
        {
            "protocol": "staged_nve",
            "temperature_K": 900.0,
            "pressure_GPa": 0.0,
            "timestep_ps": 0.001,
            "warmup_steps": 10,
            "npt_equilibration_steps": 10,
            "nvt_equilibration_steps": 10,
            "nve_pre_equilibration_steps": 10,
            "production_steps": 100,
            "dump_every": 10,
            "thermo_every": 10,
            "tdamp_ps": 0.1,
            "pdamp_ps": 1.0,
            "max_temperature_deviation_K": 25.0,
            "max_pressure_deviation_GPa": 0.5,
            "max_cell_relative_deviation": 0.01,
            "max_nve_energy_drift_eV_per_atom_ps": 0.001,
            "max_temperature_trend_K_per_ns": 10.0,
            "replica_seeds": [1729],
        }
    )
    samples = tuple(
        DiffusionThermoSample(step, 900.0, 1.0, -10.0, 2.0, -8.0, 100.0)
        for step in (100, 200)
    )
    result = qualify_production_outputs(
        samples,
        np.asarray([np.eye(3) * 10.0, np.eye(3) * 10.01]),
        atom_count=10,
        protocol=DiffusionProtocol.STAGED_NVE,
        source_hash="a" * 64,
        parameters=parameters,
    )

    assert not result.qualified
    assert any(
        metric.metric == "pressure_mean_deviation_GPa" and not metric.passed
        for metric in result.metrics
    )
