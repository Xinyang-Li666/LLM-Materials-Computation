import pytest
from llm_materials.analysis.local_structure_models import LocalStructureAnalysisParameters


def strain_parameters(**updates):
    data = dict(
        current_ref="current",
        analyses=["strain"],
        reference_ref="reference",
        reference_frame=0,
        reference_kind="static_parent",
        strain_views=["total", "internal"],
        neighbors={"cutoff": 3.1},
        frames={"indices": [0], "plan_ref": "discussion:test", "reason": "静态结构"},
        type_map={1: "Al"},
    )
    return {**data, **updates}


@pytest.mark.parametrize(
    "change",
    [
        {"reference_ref": None},
        {"reference_frame": None},
        {"neighbors": None},
        {"frames": {"indices": [], "plan_ref": "x", "reason": "x"}},
        {"frames": {"indices": [-1], "plan_ref": "x", "reason": "x"}},
        {"frames": {"indices": [0, 0], "plan_ref": "x", "reason": "x"}},
        {"neighbors": {"cutoff": -1}},
        {"strain_views": []},
    ],
)
def test_invalid_parameters(change):
    with pytest.raises(ValueError):
        LocalStructureAnalysisParameters.model_validate(strain_parameters(**change))


def test_defaults_and_optional_dependency_free_models():
    p = LocalStructureAnalysisParameters.model_validate(strain_parameters())
    assert p.stress_contribution == "virial"
    assert p.volume_method == "voronoi"


def test_total_source_cannot_be_mislabeled_virial():
    with pytest.raises(ValueError, match="contribution"):
        LocalStructureAnalysisParameters.model_validate(
            strain_parameters(
                analyses=["stress"],
                stress_source={
                    "kind": "normalized_stress",
                    "unit": "GPa",
                    "contribution": "total",
                    "columns": ["a", "b", "c", "d", "e", "f"],
                },
            )
        )
