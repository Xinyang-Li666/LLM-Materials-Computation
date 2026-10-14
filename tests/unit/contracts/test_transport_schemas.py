import json
from pathlib import Path

import pytest
from llm_materials.schema_export import SCHEMAS


@pytest.mark.parametrize(
    "name",
    [name for name in SCHEMAS if "transport" in name or name == "recipes/viscosity-recipe-card"],
)
def test_transport_schema_snapshot(name):
    root = Path(__file__).parents[3]
    stored = json.loads((root / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8"))
    assert stored == SCHEMAS[name].model_json_schema()
