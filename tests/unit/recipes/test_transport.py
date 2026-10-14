from __future__ import annotations

import pytest
from llm_materials.recipes.transport import TransportParameters, build_transport_recipe_cards
from pydantic import ValidationError


def parameters(**changes):
    data = dict(
        temperature_K=900,
        pressure_GPa=0,
        timestep_ps=0.001,
        warmup_steps=100,
        npt_equilibration_steps=200,
        nvt_equilibration_steps=200,
        nve_pre_equilibration_steps=100,
        production_steps=1000,
        sample_every=10,
        trajectory_every=100,
        tdamp_ps=0.1,
        pdamp_ps=1,
        max_temperature_deviation_K=20,
        max_pressure_deviation_GPa=0.2,
        max_cell_relative_deviation=0.01,
        max_nve_energy_drift_eV_per_atom_ps=0.001,
        max_temperature_trend_K_per_ns=50,
    )
    data.update(changes)
    return TransportParameters(**data)


def test_five_replicas_and_two_separate_hash_bound_cards():
    p = parameters()
    assert p.replicas == 5
    assert len(set(p.replica_seeds)) == 5
    cards = build_transport_recipe_cards(p)
    assert [c.property_kind.value for c in cards] == ["thermal_conductivity", "shear_viscosity"]
    assert cards[0].analysis_contract["components"] == ["xx", "yy", "zz"]
    assert cards[1].analysis_contract["components"] == ["xy", "xz", "yz"]
    assert all(c.analysis_contract["mean"] == "arithmetic" for c in cards)
    assert cards[0].content_hash != cards[1].content_hash
    for card in cards:
        card.assert_integrity()


@pytest.mark.parametrize(
    "changes",
    [
        {"replicas": True},
        {"replicas": 0},
        {"replicas": -1},
        {"units": "real"},
        {"replica_seeds": (1, 1, 3, 4, 5)},
        {"replica_seeds": (1,)},
        {"properties": ()},
        {"properties": ("shear_viscosity", "shear_viscosity")},
        {"sample_every": 11},
        {"timestep_ps": float("nan")},
    ],
)
def test_rejects_invalid_frozen_controls(changes):
    with pytest.raises(ValidationError):
        parameters(**changes)


def test_single_replica_viscosity_card():
    p = parameters(replicas=1, properties=("shear_viscosity",))
    assert len(p.replica_seeds) == 1
    assert len(build_transport_recipe_cards(p)) == 1
