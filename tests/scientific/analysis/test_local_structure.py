"""Contract probes against the mature OVITO strain implementation."""

import numpy as np
import pytest


def fcc_data():
    from ase.build import bulk
    from ovito.io.ase import ase_to_ovito

    atoms = bulk("Al", "fcc", a=4.0, cubic=True).repeat((3, 3, 3))
    data = ase_to_ovito(atoms)
    data.particles_.create_property("Particle Identifier", data=np.arange(len(atoms)) + 10)
    return data


def ovito_strain(current, reference, cutoff=3.1, internal=False):
    from ovito.modifiers import AtomicStrainModifier
    from ovito.pipeline import Pipeline, ReferenceConfigurationModifier, StaticSource

    modifier = AtomicStrainModifier(cutoff=cutoff, output_strain_tensors=True)
    modifier.reference = StaticSource(data=reference)
    if internal:
        modifier.affine_mapping = ReferenceConfigurationModifier.AffineMapping.ToReference
    pipeline = Pipeline(source=StaticSource(data=current))
    pipeline.modifiers.append(modifier)
    return pipeline.compute()


@pytest.mark.parametrize(
    "scale,internal,expected", [(1.0, False, 0.0), (1.02, False, 0.0202), (1.02, True, 0.0)]
)
def test_tool_affine_views(scale, internal, expected):
    reference = fcc_data()
    current = reference.clone()
    current.particles_["Position_"][:] *= scale
    current.cell_[...] *= scale
    result = ovito_strain(current, reference, internal=internal)
    assert result.attributes["AtomicStrain.invalid_particle_count"] == 0
    np.testing.assert_allclose(
        np.asarray(result.particles["Strain Tensor"])[:, :3], expected, atol=1e-10
    )


def test_tool_vacancy_common_ids_and_voronoi():
    from ovito.modifiers import VoronoiAnalysisModifier
    from ovito.pipeline import Pipeline, StaticSource

    reference = fcc_data()
    reference.particles_.delete_indices([0])
    current = reference.clone()
    result = ovito_strain(current, reference)
    assert len(result.particles["Strain Tensor"]) == 107
    np.testing.assert_allclose(result.particles["Strain Tensor"], 0, atol=1e-10)
    pipeline = Pipeline(source=StaticSource(data=current))
    pipeline.modifiers.append(VoronoiAnalysisModifier())
    volumes = np.asarray(pipeline.compute().particles["Atomic Volume"])
    assert np.all(volumes > 0)
    assert volumes.sum() == pytest.approx(abs(np.linalg.det(np.asarray(current.cell)[:, :3])))


def test_tool_degenerate_neighbors_are_marked():
    reference = fcc_data()
    result = ovito_strain(reference.clone(), reference, cutoff=0.1)
    assert result.attributes["AtomicStrain.invalid_particle_count"] == 108


def test_tool_shear_tensor_component_order():
    reference = fcc_data()
    current = reference.clone()
    deformation = np.array([[1.0, 0.02, 0], [0, 1.0, 0], [0, 0, 1.0]])
    current.particles_["Position_"][:] = np.asarray(current.particles.positions) @ deformation.T
    current.cell_[:, :3] = deformation @ np.asarray(current.cell)[:, :3]
    result = ovito_strain(current, reference)
    expected = np.tile([0, 0.0002, 0, 0.01, 0, 0], (108, 1))
    np.testing.assert_allclose(result.particles["Strain Tensor"], expected, atol=1e-10)


def test_tool_rotation_and_triclinic():
    reference = fcc_data()
    shear = np.array([[1.0, 0.15, 0], [0, 1, 0], [0, 0, 1.0]])
    reference.particles_["Position_"][:] = np.asarray(reference.particles.positions) @ shear.T
    reference.cell_[:, :3] = shear @ np.asarray(reference.cell)[:, :3]
    angle = 0.2
    rotation = np.array(
        [[np.cos(angle), -np.sin(angle), 0], [np.sin(angle), np.cos(angle), 0], [0, 0, 1.0]]
    )
    current = reference.clone()
    current.particles_["Position_"][:] = np.asarray(current.particles.positions) @ rotation.T
    current.cell_[:, :3] = rotation @ np.asarray(current.cell)[:, :3]
    result = ovito_strain(current, reference)
    np.testing.assert_allclose(result.particles["Strain Tensor"], 0, atol=1e-10)


@pytest.mark.parametrize("mode", ["cutoff", "fixed_reference_count"])
def test_adapter_vacancy_and_both_views(mode):
    from llm_materials.analysis.local_structure import analyze_local_structure_frame
    from llm_materials.analysis.local_structure_io import frame_from_data
    from llm_materials.analysis.local_structure_models import LocalStructureAnalysisParameters

    ref = fcc_data()
    current = ref.clone()
    current.particles_.delete_indices([0])
    current.particles_["Position_"][:] *= 1.02
    current.cell_[...] *= 1.02
    neighbors = {"cutoff": 3.1} if mode == "cutoff" else {"mode": mode, "count": 12}
    p = LocalStructureAnalysisParameters.model_validate(
        dict(
            current_ref="cur",
            analyses=["strain"],
            reference_ref="ref",
            reference_frame=0,
            reference_kind="static_parent",
            strain_views=["total", "internal"],
            neighbors=neighbors,
            frames={"indices": [0], "plan_ref": "discussion:1", "reason": "测试"},
            type_map={1: "Al"},
        )
    )
    result = analyze_local_structure_frame(
        frame_from_data(current, 0, {1: "Al"}), frame_from_data(ref, 0, {1: "Al"}), p
    )
    assert result["missing_reference_ids"] == [10]
    assert len(result["ids"]) == 107
    np.testing.assert_allclose(result["metrics"]["total.mean_normal_strain"], 0.0202, atol=1e-9)
    np.testing.assert_allclose(result["metrics"]["internal.mean_normal_strain"], 0, atol=1e-9)


@pytest.mark.parametrize("contribution", ["virial", "total"])
def test_stress_adapter_real_voronoi_and_declared_total(contribution):
    from llm_materials.analysis.local_structure import analyze_local_structure_frame
    from llm_materials.analysis.local_structure_io import frame_from_data
    from llm_materials.analysis.local_structure_models import LocalStructureAnalysisParameters

    data = fcc_data()
    for column in "abcdef":
        data.particles_.create_property(column, data=np.ones(108) * 10000)
    p = LocalStructureAnalysisParameters.model_validate(
        dict(
            current_ref="cur",
            analyses=["stress"],
            stress_contribution=contribution,
            stress_source=dict(
                kind="lammps_stress_volume",
                unit="bar*angstrom^3",
                contribution=contribution,
                columns=list("abcdef"),
            ),
            frames=dict(indices=[0], plan_ref="discussion:1", reason="静态测试"),
            type_map={1: "Al"},
        )
    )
    result = analyze_local_structure_frame(frame_from_data(data, 0, {1: "Al"}), None, p)
    assert not result["issues"]
    np.testing.assert_allclose(result["metrics"]["stress.tensor_GPa"], 0.0625)


def test_sublattice_cutoff_and_explicit_id_remapping():
    from llm_materials.analysis.local_structure import analyze_local_structure_frame
    from llm_materials.analysis.local_structure_io import frame_from_data
    from llm_materials.analysis.local_structure_models import LocalStructureAnalysisParameters

    ref = fcc_data()
    cur = ref.clone()
    cur.particles_.create_property("Particle Identifier", data=np.arange(108) + 1000)
    p = LocalStructureAnalysisParameters.model_validate(
        dict(
            current_ref="cur",
            analyses=["strain"],
            reference_ref="ref",
            reference_frame=0,
            reference_kind="static_parent",
            strain_views=["total"],
            neighbors=dict(by_sublattice={"A": 3.1, "B": 4.1}),
            frames=dict(indices=[0], plan_ref="x", reason="子晶格测试"),
            type_map={1: "Al"},
        )
    )
    mapping = {
        "current_to_reference": {str(i + 1000): i + 10 for i in range(108)},
        "sublattices": {str(i + 10): "A" if i % 2 else "B" for i in range(108)},
    }
    result = analyze_local_structure_frame(
        frame_from_data(cur, 0, {1: "Al"}), frame_from_data(ref, 0, {1: "Al"}), p, mapping
    )
    assert not result["issues"]
    np.testing.assert_allclose(result["metrics"]["total.strain_tensor"], 0, atol=1e-10)


def test_unsupported_internal_view_keeps_valid_total_view():
    from llm_materials.analysis.local_structure import analyze_local_structure_frame
    from llm_materials.analysis.local_structure_io import frame_from_data
    from llm_materials.analysis.local_structure_models import LocalStructureAnalysisParameters

    reference = fcc_data()
    reference.cell_.pbc = (False, False, False)
    p = LocalStructureAnalysisParameters.model_validate(
        dict(
            current_ref="cur",
            analyses=["strain"],
            reference_ref="ref",
            reference_frame=0,
            reference_kind="static_parent",
            strain_views=["total", "internal"],
            neighbors={"cutoff": 3.1},
            frames=dict(indices=[0], plan_ref="x", reason="部分视角"),
            type_map={1: "Al"},
        )
    )
    frame = frame_from_data(reference, 0, {1: "Al"})
    result = analyze_local_structure_frame(frame, frame, p)
    assert "total.strain_tensor" in result["metrics"]
    assert "internal.strain_tensor" not in result["metrics"]
    assert any("periodic" in issue for issue in result["issues"])
