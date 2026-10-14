import json
from pathlib import Path

import pytest
from llm_materials.matgen.models import StructureRequest, TrajectoryReviewRequest
from llm_materials.matgen.surface_gate import SurfaceSelection
from pydantic import BaseModel

ROOT = Path(__file__).parents[3]


@pytest.mark.parametrize(
    ("filename", "model"),
    [
        ("vacancy-request.json", StructureRequest),
        ("solid-solution-request.json", StructureRequest),
        ("surface-selection.json", SurfaceSelection),
        ("trajectory-review-request.json", TrajectoryReviewRequest),
    ],
)
def test_public_examples_are_validated_contracts(
    filename: str, model: type[BaseModel]
) -> None:
    path = ROOT / "examples" / "matgen" / filename
    data = json.loads(path.read_text(encoding="utf-8"))

    assert model.model_validate(data)
