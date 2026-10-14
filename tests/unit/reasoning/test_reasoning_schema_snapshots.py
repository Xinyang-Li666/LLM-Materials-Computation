import json
from pathlib import Path

from scientific_reasoning.schema_export import SCHEMAS, export_schemas

PROJECT_SCHEMAS = Path(__file__).parents[3] / "schemas"


def test_reasoning_contract_schemas_are_exported_deterministically(tmp_path: Path) -> None:
    first = export_schemas(tmp_path)
    first_contents = {path.relative_to(tmp_path): path.read_bytes() for path in first}
    second = export_schemas(tmp_path)

    assert {name for name in SCHEMAS if name.startswith("reasoning/")} == {
        "reasoning/evidence-authorization",
        "reasoning/evidence-license",
        "reasoning/evidence-ref",
        "reasoning/knowledge-scope",
        "reasoning/reasoning-request",
        "reasoning/reasoning-result",
        "reasoning/knowledge-health-result",
        "reasoning/model-call-record",
        "reasoning/routing-request",
        "reasoning/routing-result",
    }
    assert first_contents == {path.relative_to(tmp_path): path.read_bytes() for path in second}
    for content in first_contents.values():
        schema = json.loads(content)
        assert schema["additionalProperties"] is False
    for relative, content in first_contents.items():
        assert (PROJECT_SCHEMAS / relative).read_bytes() == content
