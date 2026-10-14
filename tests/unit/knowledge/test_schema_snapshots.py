import json
from pathlib import Path

from scientific_reasoning.schema_export import SCHEMAS, export_schemas

PROJECT_SCHEMAS = Path(__file__).parents[3] / "schemas"


def test_knowledge_contract_schemas_are_exported_deterministically(tmp_path: Path) -> None:
    written = export_schemas(tmp_path)
    knowledge = {
        path.relative_to(tmp_path): path.read_bytes()
        for path in written
        if path.relative_to(tmp_path).parts[0] == "knowledge"
    }

    assert {str(path).replace("\\", "/") for path in knowledge} == {
        "knowledge/ingest-record.schema.json",
        "knowledge/knowledge-chunk.schema.json",
        "knowledge/knowledge-source.schema.json",
    }
    for relative, content in knowledge.items():
        assert json.loads(content)["additionalProperties"] is False
        assert (PROJECT_SCHEMAS / relative).read_bytes() == content
    assert "knowledge/knowledge-source" in SCHEMAS
