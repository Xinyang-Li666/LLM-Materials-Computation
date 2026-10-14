from copy import deepcopy

import pytest
from llm_materials.contracts.model import ModelUsageContract
from pydantic import ValidationError


def valid_model_data() -> dict[str, object]:
    return {
        "model_id": "dp-al-v1",
        "file_ref": "models/dp-al-v1/model.pb",
        "file_hash": "b" * 64,
        "model_format": "deepmd",
        "type_map": {"Al": 0},
        "material_scope": ["elemental aluminium"],
        "composition_ranges": {"Al": {"minimum": 1.0, "maximum": 1.0}},
        "structure_types": ["fcc", "liquid"],
        "temperature_range_K": {"minimum": 300, "maximum": 1500},
        "pressure_range_GPa": {"minimum": 0, "maximum": 10},
        "supported_properties": ["energy", "force", "virial"],
        "forbidden_regions": ["temperatures above 1500 K"],
        "known_limitations": ["not validated for surfaces"],
        "source": "user_provided",
        "citation": "User-provided model; citation pending.",
        "license": "user-restricted",
        "distribution_policy": "private",
    }


def test_model_usage_contract_accepts_explicit_boundary() -> None:
    contract = ModelUsageContract.model_validate(valid_model_data())

    assert contract.type_map == {"Al": 0}
    assert contract.temperature_range_K.maximum == 1500


def test_model_usage_contract_rejects_duplicate_type_indices() -> None:
    data = valid_model_data()
    data["type_map"] = {"Al": 0, "Mg": 0}

    with pytest.raises(ValidationError, match="unique"):
        ModelUsageContract.model_validate(data)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("temperature_range_K", {"minimum": 1500, "maximum": 300}),
        ("pressure_range_GPa", {"minimum": 10, "maximum": 0}),
        ("composition_ranges", {"Al": {"minimum": 1.0, "maximum": 0.5}}),
    ],
)
def test_model_usage_contract_rejects_reversed_ranges(field: str, value: object) -> None:
    data = valid_model_data()
    data[field] = value

    with pytest.raises(ValidationError, match="maximum"):
        ModelUsageContract.model_validate(data)


@pytest.mark.parametrize("field", ["type_map", "material_scope", "structure_types"])
def test_model_usage_contract_rejects_empty_boundaries(field: str) -> None:
    data = deepcopy(valid_model_data())
    data[field] = {} if field == "type_map" else []

    with pytest.raises(ValidationError):
        ModelUsageContract.model_validate(data)


def test_model_usage_contract_rejects_unknown_fields() -> None:
    data = valid_model_data()
    data["secret_training_data"] = "unknown"

    with pytest.raises(ValidationError, match="secret_training_data"):
        ModelUsageContract.model_validate(data)
