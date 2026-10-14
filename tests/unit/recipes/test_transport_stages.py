from __future__ import annotations

import pytest
from llm_materials.recipes.transport import (
    TransportCapabilityReceipt,
    build_transport_inputs,
)
from llm_materials.recipes.transport_render import potential_input


def test_probe_preparation_does_not_require_its_own_receipt():
    from tests.unit.recipes.test_transport import parameters
    from tests.unit.recipes.test_transport_render import binding

    p = parameters(replicas=1)
    bundle = build_transport_inputs(
        binding=binding(),
        parameters=p,
        run_id="gk1",
        stage="probe",
        structure_path="structure.data",
    )
    assert not bundle.production_ready
    assert len(bundle.tasks) == 1
    assert "run 0" in bundle.tasks[0].input_text
    assert "heat/flux" in bundle.tasks[0].input_text
    assert potential_input(binding(), 900, 0)


def test_npt_is_shared_and_requires_no_heat_current_receipt():
    from tests.unit.recipes.test_transport import parameters
    from tests.unit.recipes.test_transport_render import binding

    bundle = build_transport_inputs(
        binding=binding(),
        parameters=parameters(),
        run_id="gk1",
        stage="npt_equilibration",
        structure_path="structure.data",
    )
    assert len(bundle.tasks) == 1
    assert "gk1" in bundle.tasks[0].task_id


def test_capability_receipt_bound_to_actual_backend_and_model():
    from tests.unit.recipes.test_transport_render import binding

    r = TransportCapabilityReceipt(
        model_hash="f" * 64,
        backend_hash="b" * 64,
        lammps_version="test",
        deepmd_version="test",
        properties=("thermal_conductivity", "shear_viscosity"),
        evidence_hash="c" * 64,
        heat_current_applicable=True,
        reference_frame="zero-total-momentum",
        heat_current_domain="single_component",
    )
    r.check(binding(), ("thermal_conductivity",), "b" * 64)
    with pytest.raises(ValueError, match="backend"):
        r.check(binding(), ("thermal_conductivity",), "a" * 64)


def test_drift_qualification_is_computed_from_actual_timeseries():
    from llm_materials.workflow.transport_steps import qualify_transport_drift

    from tests.unit.analysis.test_transport_qualification import setup_data
    from tests.unit.recipes.test_transport import parameters

    series, _, _ = setup_data()
    receipt = qualify_transport_drift(
        series,
        parameters(temperature_K=300),
        parent_task_id="gk-drift-1729",
        model_hash="f" * 64,
        restart_path="drift.restart",
        restart_hash="a" * 64,
        source_attempt_id="attempt-1",
        source_scheduler_job_id="5134522",
    )
    assert receipt.mean_temperature_K == 300
    assert abs(receipt.energy_drift_eV_per_atom_ps) < 1e-12
    assert receipt.source_hash == series.contract.source_hash
    assert receipt.replica_id == series.contract.replica_id
    assert receipt.segment_id == series.contract.segment_id
    assert receipt.source_attempt_id == "attempt-1"
    assert receipt.source_scheduler_job_id == "5134522"
    assert receipt.start_step == 1
    assert receipt.end_step == 1000
    assert receipt.start_time_ps == pytest.approx(0.01)
    assert receipt.end_time_ps == pytest.approx(10.0)


def test_joint_production_requires_each_replica_drift_and_frozen_identity():
    from llm_materials.recipes.diffusion import EquilibratedCellReceipt
    from llm_materials.recipes.transport import TransportStageReceipt
    from llm_materials.workflow.approval import content_hash

    from tests.unit.recipes.test_transport import parameters
    from tests.unit.recipes.test_transport_render import binding

    p = parameters(replicas=2)
    cell = EquilibratedCellReceipt(
        parent_task_id="gk1-npt",
        parent_attempt_id="a1",
        source_hash="a" * 64,
        window_start_step=10,
        window_end_step=100,
        mean_cell=((10.0, 0.0, 0.0), (0.0, 10.0, 0.0), (0.0, 0.0, 10.0)),
        lower_bounds_A=(0.0, 0.0, 0.0),
        mean_temperature_K=900,
        mean_pressure_GPa=0,
        relative_cell_spread=0.001,
        qualified=True,
        failure_codes=(),
    )
    drifts = tuple(
        TransportStageReceipt(
            parent_task_id=f"gk1-drift-{seed}",
            model_hash="f" * 64,
            parameters_hash=content_hash(p),
            source_hash="b" * 64,
            restart_hash="c" * 64,
            restart_path="drift.restart",
            mean_temperature_K=900,
            cell_relative_deviation=0,
            energy_drift_eV_per_atom_ps=0,
        )
        for seed in p.replica_seeds
    )
    capability = TransportCapabilityReceipt(
        model_hash="f" * 64,
        backend_hash="b" * 64,
        lammps_version="test",
        deepmd_version="test",
        properties=p.properties,
        evidence_hash="d" * 64,
        heat_current_applicable=True,
        reference_frame="zero-total-momentum",
        heat_current_domain="single_component",
    )
    kwargs = dict(
        binding=binding(),
        parameters=p,
        run_id="gk1",
        stage="production",
        structure_path="structure.data",
        cell_receipt=cell,
        drift_receipts=drifts,
        capability=capability,
        backend_hash="b" * 64,
    )
    assert len(build_transport_inputs(**kwargs).tasks) == 2
    with pytest.raises(ValueError, match="per replica"):
        build_transport_inputs(**{**kwargs, "drift_receipts": drifts[:1]})
