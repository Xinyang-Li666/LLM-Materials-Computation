from __future__ import annotations

import pytest
import shlex
from io import StringIO

import numpy as np
from llm_materials.potentials.dp import DPModelBinding
from llm_materials.recipes.transport_render import render_transport_production


def binding():
    return DPModelBinding(
        model_contract_id="transport-model",
        model_ref="model.pb",
        model_hash="f" * 64,
        model_format="deepmd",
        type_map={"Al": 0},
        lammps_type_ids={"Al": 1},
        atomic_masses={"Al": 26.98},
        pair_style="deepmd model.pb",
        pair_coeff="* *",
        supported_computes=("energy", "force", "virial"),
        software_constraints=("LAMMPS",),
        temperature_range_K=(0, 2000),
        pressure_range_GPa=(-5, 5),
    )


def test_joint_production_is_one_nve_run_with_instantaneous_outputs():
    text = render_transport_production(
        binding=binding(),
        restart_path="drift.restart",
        timestep_ps=0.001,
        steps=1000,
        sample_every=10,
        trajectory_every=100,
        properties=("thermal_conductivity", "shear_viscosity"),
    )
    assert text.count("run 1000") == 1
    assert "fix production all nve" in text
    assert " nvt " not in text and " npt " not in text
    assert "centroid/stress/atom NULL virial" in text
    assert "pressure transport_temp" in text
    assert "ave/time 10 1 10" in text
    assert "c_transport_heat[1]" in text and "c_transport_pressure[4]" in text
    assert "thermo_modify norm no" in text
    assert "format float %.17g" in text


def test_viscosity_only_has_no_heat_flux_requirement():
    text = render_transport_production(
        binding=binding(),
        restart_path="drift.restart",
        timestep_ps=0.001,
        steps=1000,
        sample_every=10,
        trajectory_every=100,
        properties=("shear_viscosity",),
    )
    assert "heat/flux" not in text


@pytest.mark.parametrize("properties,count", [
    (("thermal_conductivity",), 7),
    (("shear_viscosity",), 10),
    (("thermal_conductivity", "shear_viscosity"), 13),
])
def test_sampling_format_round_trips_distinct_numeric_columns(properties, count):
    text = render_transport_production(
        binding=binding(), restart_path="drift.restart", timestep_ps=0.001,
        steps=1000, sample_every=10, trajectory_every=100, properties=properties,
    )
    tokens = shlex.split(next(line for line in text.splitlines()
                            if line.startswith("fix sampling ")))
    fmt = tokens[tokens.index("format") + 1]
    values = [1.2345678901234567 * (i + 1) for i in range(count)]
    # fix ave/time writes the integer timestep, then this format for each value.
    row = "10" + "".join(fmt % value for value in values) + "\n"
    parsed = np.loadtxt(StringIO(row), ndmin=2)
    assert parsed.shape == (1, count + 1)
    np.testing.assert_array_equal(parsed[0], [10, *values])


@pytest.mark.parametrize("path", ["../secret", "x\nrun 99", "C:/file", "x;bad"])
def test_generated_paths_reject_lammps_command_injection(path):
    with pytest.raises(ValueError):
        render_transport_production(
            binding=binding(),
            restart_path=path,
            timestep_ps=0.001,
            steps=1000,
            sample_every=10,
            trajectory_every=100,
            properties=("shear_viscosity",),
        )
