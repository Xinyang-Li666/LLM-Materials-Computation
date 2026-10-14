from __future__ import annotations

import hashlib
import json

import numpy as np
import pytest
from llm_materials.analysis.models import AnalysisRequest
from llm_materials.analysis.runner import AnalysisArtifactMap, AnalysisRunError, run_analysis


def request_files(tmp_path):
    from llm_materials.recipes.transport import build_transport_recipe_cards

    from tests.unit.analysis.test_transport_qualification import setup_data
    from tests.unit.recipes.test_transport import parameters

    s, p, q = setup_data()
    # Contract uses sample stride 10 at 0.001 ps to match the same 0.01 ps interval.
    c = s.contract.model_dump(mode="json")
    c.update(sample_every=10, timestep_ps=0.001, first_step=10)
    rows = np.column_stack(
        (
            np.arange(1, 1001) * 10,
            np.zeros((1000, 3)),
            s.shear_pressure,
            s.temperature_K,
            s.energy_eV,
            s.volume_A3,
            s.pressure_bar,
        )
    )
    path = tmp_path / "transport.dat"
    np.savetxt(path, rows, fmt="%.17g")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    c["source_hash"] = digest
    # Freeze exactly the production stride in the method card.
    card = build_transport_recipe_cards(
        parameters(
            replicas=1,
            properties=("shear_viscosity",),
            temperature_K=300,
            production_steps=10000,
        )
    )[0]
    qualified = q.model_dump(mode="json")
    qualified.update(source_hash=digest, recipe_hash=card.content_hash)
    reference = "artifact://r1/transport"
    request = AnalysisRequest(
        analysis_id="eta",
        study_id="transport",
        property_kind="shear_viscosity",
        run_refs=("run://r1",),
        artifact_refs=(reference,),
        artifact_hashes={reference: digest},
        recipe_ref=f"recipe://{card.recipe_id}/{card.content_hash}",
        parameters={
            "transport_analysis": p.model_dump(mode="json"),
            "transport_contracts": {reference: c},
            "transport_qualifications": [qualified],
            "transport_recipe": card.model_dump(mode="json"),
            "model_hash": q.model_hash,
        },
        unit_system=dict(
            time="ps", length="angstrom", energy="eV", pressure="bar", volume="angstrom^3"
        ),
        volume_definition=dict(method="constant", source_ref="parameter://fixed-cell"),
        output_root="analysis/eta",
    )
    req = tmp_path / "request.json"
    mapping = tmp_path / "map.json"
    req.write_text(request.model_dump_json(), encoding="utf-8")
    mapping.write_text(
        AnalysisArtifactMap(files={reference: path.name}).model_dump_json(), encoding="utf-8"
    )
    return req, mapping


def test_runner_outputs_three_components_mean_and_reuses_cache(tmp_path):
    req, mapping = request_files(tmp_path)
    out = tmp_path / "out"
    record = run_analysis(req, mapping, out)
    assert len(record.claims) == 4
    assert [claim.conditions["component"] for claim in record.claims] == ["xy", "xz", "yz", "mean"]
    assert (out / "transport-results.csv").is_file()
    assert (out / "transport-integrals.svg").is_file()
    assert run_analysis(req, mapping, out).content_hash == record.content_hash


def test_analyzer_identity_binds_transport_recipe_and_stage_wiring():
    from llm_materials.analysis.cache import analyzer_identity

    sources = analyzer_identity()["source_hashes"]
    assert "recipes/transport.py" in sources
    assert "recipes/transport_render.py" in sources
    assert "workflow/transport_steps.py" in sources


def test_runner_rejects_qualification_recipe_mismatch(tmp_path):
    req, mapping = request_files(tmp_path)
    raw = json.loads(req.read_text())
    raw["parameters"]["transport_qualifications"][0]["recipe_hash"] = "1" * 64
    req.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(AnalysisRunError, match="recipe"):
        run_analysis(req, mapping, tmp_path / "out")
