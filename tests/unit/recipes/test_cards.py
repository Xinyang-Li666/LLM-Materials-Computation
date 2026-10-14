from copy import deepcopy

import pytest
from llm_materials.recipes.base import (
    DiffusionRecipeCard,
    ElasticRecipeCard,
    RecipeCard,
    ThermalConductivityRecipeCard,
)
from llm_materials.recipes.registry import RecipeRegistry, RecipeVersionConflict
from pydantic import ValidationError


def valid_recipe_data() -> dict[str, object]:
    return {
        "recipe_id": "diffusion-dp",
        "recipe_version": 1,
        "property_kind": "diffusion",
        "applicability": {
            "material_systems": ["bulk crystalline and molten systems"],
            "structure_types": ["bulk"],
            "temperature_range_K": {"minimum": 300, "maximum": 4000},
            "pressure_range_GPa": {"minimum": 0, "maximum": 10},
            "required_model_properties": ["energy", "force", "virial"],
        },
        "evidence_refs": ["manual://lammps/fix_npt"],
        "parameter_schema": {
            "temperature_K": {
                "kind": "number",
                "unit": "K",
                "description": "Target temperature",
            },
            "replicas": {
                "kind": "integer",
                "unit": None,
                "description": "Independent production replicas",
            },
            "protocol": {
                "kind": "string",
                "unit": None,
                "description": "Approved ensemble sequence",
            },
        },
        "parameter_values": {
            "temperature_K": 1200.0,
            "replicas": 4,
            "protocol": "npt_nvt_nve",
        },
        "adjustable_ranges": {
            "temperature_K": {"minimum": 300, "maximum": 4000},
            "replicas": {"minimum": 1, "maximum": 16},
        },
        "stages": [
            {
                "stage_id": "equilibrate-npt",
                "purpose": "Equilibrate volume and temperature",
                "ensemble": "npt",
                "parameters": {"steps": 10000},
                "expected_outputs": ["restart.npt", "cell-history.dat"],
            }
        ],
        "expected_outputs": [
            {
                "path": "trajectory.dump",
                "artifact_kind": "trajectory",
                "required": True,
                "unit": None,
            }
        ],
        "validation_rules": [
            {
                "rule_id": "finite-state",
                "severity": "error",
                "description": "Energy, force and virial must remain finite",
            }
        ],
        "analysis_contract": {
            "analysis_kind": "msd_diffusion",
            "required_fields": ["id", "type", "xu", "yu", "zu"],
        },
        "recovery_rules": [
            {
                "failure_code": "walltime",
                "action": "resume_from_approved_restart",
                "max_applications": 1,
            }
        ],
        "stop_conditions": ["non-finite energy", "model boundary exceeded"],
    }


def make_card(data: dict[str, object] | None = None) -> RecipeCard:
    return RecipeCard.create(**(data or valid_recipe_data()))


def test_recipe_card_covers_executable_method_contract() -> None:
    card = make_card()

    assert card.recipe_id == "diffusion-dp"
    assert card.parameter_values["temperature_K"] == 1200.0
    assert card.stages[0].ensemble == "npt"
    assert card.expected_outputs[0].required is True
    assert len(card.content_hash) == 64


def test_recipe_card_hash_is_canonical_and_tamper_evident() -> None:
    first = valid_recipe_data()
    second = deepcopy(first)
    second["parameter_values"] = {
        "protocol": "npt_nvt_nve",
        "replicas": 4,
        "temperature_K": 1200.0,
    }

    assert make_card(first).content_hash == make_card(second).content_hash

    serialized = make_card(first).model_dump(mode="json")
    serialized["parameter_values"]["temperature_K"] = 1300.0
    with pytest.raises(ValidationError, match="content_hash"):
        RecipeCard.model_validate(serialized)


def test_recipe_card_validates_parameter_schema_and_adjustable_ranges() -> None:
    data = valid_recipe_data()
    data["parameter_values"] = {
        "temperature_K": 5000.0,
        "replicas": 4,
        "protocol": "npt_nvt_nve",
    }

    with pytest.raises(ValidationError, match="temperature_K"):
        make_card(data)


def test_recipe_card_is_immutable() -> None:
    card = make_card()

    with pytest.raises(ValidationError, match="frozen"):
        card.recipe_version = 2


def test_registry_rejects_nested_content_tampering() -> None:
    registry = RecipeRegistry()
    card = make_card()
    card.parameter_values["temperature_K"] = 1300.0

    with pytest.raises(RecipeVersionConflict, match="content_hash"):
        registry.register(card)


def test_registry_allows_new_run_parameters_but_not_same_version_method_rewrite() -> None:
    registry = RecipeRegistry()
    first = make_card()
    registry.register(first)

    alternate_data = valid_recipe_data()
    alternate_data["parameter_values"] = {
        "temperature_K": 1400.0,
        "replicas": 4,
        "protocol": "npt_nvt_nve",
    }
    alternate = make_card(alternate_data)
    registry.register(alternate)

    assert first.definition_hash == alternate.definition_hash
    assert first.content_hash != alternate.content_hash
    registry.bind_run("run-1200", first)
    registry.bind_run("run-1400", alternate)

    rewritten_data = valid_recipe_data()
    rewritten_data["validation_rules"] = [
        {
            "rule_id": "finite-state",
            "severity": "warning",
            "description": "Energy, force and virial must remain finite",
        }
    ]
    with pytest.raises(RecipeVersionConflict, match="new recipe_version"):
        registry.register(make_card(rewritten_data))

    with pytest.raises(RecipeVersionConflict, match="run-1200"):
        registry.bind_run("run-1200", alternate)


@pytest.mark.parametrize(
    ("model", "kind"),
    [
        (ElasticRecipeCard, "elastic"),
        (DiffusionRecipeCard, "diffusion"),
        (ThermalConductivityRecipeCard, "thermal_conductivity"),
    ],
)
def test_property_specific_recipe_cards_fix_property_kind(
    model: type[RecipeCard], kind: str
) -> None:
    data = valid_recipe_data()
    data["property_kind"] = kind

    card = model.create(**data)

    assert card.property_kind == kind
