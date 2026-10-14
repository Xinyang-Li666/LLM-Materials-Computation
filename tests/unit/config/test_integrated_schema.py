from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest
from llm_materials.config.models import LocalConfig


@pytest.mark.parametrize(
    ("component", "accepted"),
    [
        ({}, True),
        ({"mode": "integrated", "root": None}, True),
        ({"root": None}, True),
        ({"root": "D:/external/LLM-MatGen"}, True),
        ({"mode": "external", "root": "D:/external/LLM-MatGen"}, True),
        ({"mode": "external"}, False),
        ({"mode": "integrated", "root": "D:/external/LLM-MatGen"}, False),
    ],
)
def test_conditional_schema_matches_runtime(component: dict[str, object], accepted: bool) -> None:
    path = Path(__file__).parents[3] / "schemas" / "config" / "local-config-v1.schema.json"
    schema = json.loads(path.read_text(encoding="utf-8"))
    payload = {"components": {"llm_matgen": component}}
    schema_valid = jsonschema.Draft202012Validator(schema).is_valid(payload)
    try:
        LocalConfig.model_validate(payload)
        runtime_valid = True
    except ValueError:
        runtime_valid = False
    assert schema_valid == runtime_valid == accepted
