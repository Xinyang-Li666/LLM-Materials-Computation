from llm_materials.potentials.dp import DPModelBinding
from llm_materials.recipes.elastic import VoigtMode, build_elastic_inputs
from llm_materials.recipes.render import SimulationStatePoint
from llm_materials.validation.static import (
    DumpOutputContract,
    StaticValidationRequest,
    validate_lammps_static,
)


def test_generated_relaxed_ion_elastic_input_passes_static_gate() -> None:
    binding = DPModelBinding(
        model_contract_id="dp-hfc-v1",
        model_ref="models/dp-hfc-v1/HEMC_R_c.pb",
        model_hash="a" * 64,
        model_format="deepmd",
        type_map={"Hf": 0, "C": 1},
        lammps_type_ids={"Hf": 1, "C": 2},
        atomic_masses={"Hf": 178.49, "C": 12.011},
        pair_style="deepmd ../HEMC_R_c.pb",
        pair_coeff="* *",
        supported_computes=("energy", "force", "virial"),
        software_constraints=("LAMMPS with DeePMD-kit",),
        temperature_range_K=(0.0, 4000.0),
        pressure_range_GPa=(-1.0, 20.0),
    )
    bundle = build_elastic_inputs(
        binding=binding,
        state=SimulationStatePoint(elements=("Hf", "C"), temperature_K=0.0, pressure_GPa=0.0),
    )
    task = next(
        item
        for item in bundle.tasks
        if item.mode is VoigtMode.XY and item.engineering_strain == 0.01
    )
    report = validate_lammps_static(
        StaticValidationRequest(
            entrypoint="in.elastic",
            files={"in.elastic": task.input_text, "potential.mod": task.potential_mod},
            expected_lammps_type_ids=binding.lammps_type_ids,
            allowed_external_paths=("../HEMC_R_c.pb",),
            recipe_kind="elastic_deformed",
            dump_contracts=(
                DumpOutputContract(
                    dump_id="trajectory",
                    path="elastic.lammpstrj",
                    sample_every=200,
                    required_fields=("id", "type", "xu", "yu", "zu", "vx", "vy", "vz"),
                ),
            ),
        )
    )

    assert report.can_generate_preflight is True
