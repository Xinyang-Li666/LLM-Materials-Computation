from datetime import UTC, datetime

import pytest
from llm_materials.matgen.adapter import MatGenAdapter
from llm_materials.matgen.models import (
    RevisionImportRequest,
    StructureArtifact,
    StructureRequest,
)
from llm_materials.matgen.surface_gate import (
    AdsorptionGateError,
    CaseQuery,
    CaseRecord,
    HistoryPolicy,
    SurfaceAdsorptionGate,
    query_history,
    resolve_history_policy,
)


def surface_artifact(termination: int, *, digest: str) -> StructureArtifact:
    return StructureArtifact(
        artifact_id=digest,
        structure_ref=f"artifacts/surface-{termination}.cif",
        format="cif",
        formula="Al",
        atom_count=16,
        structure_hash=digest,
        parent_hashes=["f" * 64],
        actual_parameters={"miller_index": [1, 1, 1], "termination": termination},
        warnings=[],
        manifest_ref="artifacts/manifest.json",
        viewer_ref="artifacts/viewer.html",
        metadata={},
    )


def adsorption_request(slab_ref: str) -> StructureRequest:
    return StructureRequest(
        request_id="adsorption-1",
        generator="adsorption",
        input_refs=[slab_ref, "inputs/O2.xyz"],
        parameters={"anchor_index": 1},
        formats={"poscar"},
        seed=0,
        max_structures=10,
        max_atoms=1000,
        viewer=True,
    )


def test_all_finite_termination_candidates_are_returned() -> None:
    gate = SurfaceAdsorptionGate()
    artifacts = [
        surface_artifact(0, digest="a" * 64),
        surface_artifact(1, digest="b" * 64),
    ]

    candidates = gate.register_candidates(artifacts)

    assert [candidate.termination for candidate in candidates] == [0, 1]
    assert len({candidate.candidate_id for candidate in candidates}) == 2


def test_truncated_surface_generation_cannot_claim_complete_candidates() -> None:
    gate = SurfaceAdsorptionGate()
    artifact = surface_artifact(0, digest="a" * 64).model_copy(
        update={"warnings": ["surface variants truncated by max_structures"]}
    )

    with pytest.raises(AdsorptionGateError, match="truncated"):
        gate.register_candidates([artifact])


def test_adsorption_requires_a_registered_hash_bound_selection(tmp_path) -> None:
    gate = SurfaceAdsorptionGate()
    artifact = surface_artifact(0, digest="a" * 64)
    candidate = gate.register_candidates([artifact])[0]
    request = adsorption_request(candidate.structure_ref)
    adapter = MatGenAdapter(tmp_path, surface_gate=gate)

    with pytest.raises(AdsorptionGateError, match="selection"):
        adapter.generate(request)

    selection = gate.select(
        candidate.candidate_id,
        expected_structure_hash=candidate.structure_hash,
        actor="researcher",
    )
    gate.authorize(request, selection)

    assert selection.selected_at <= datetime.now(UTC)
    assert selection.structure_hash == artifact.structure_hash


def test_selection_cannot_be_reused_for_changed_structure() -> None:
    gate = SurfaceAdsorptionGate()
    candidate = gate.register_candidates([surface_artifact(0, digest="a" * 64)])[0]
    selection = gate.select(
        candidate.candidate_id,
        expected_structure_hash="a" * 64,
        actor="researcher",
    )
    changed_request = adsorption_request("artifacts/changed-surface.cif")

    with pytest.raises(AdsorptionGateError, match="structure"):
        gate.authorize(changed_request, selection)


@pytest.mark.parametrize(
    ("policy", "matches", "source", "warning"),
    [
        (HistoryPolicy.OFF, ["case-1"], "algorithmic", None),
        (HistoryPolicy.PREFER, ["case-1"], "history", None),
        (HistoryPolicy.PREFER, [], "algorithmic", "no matching history"),
        (HistoryPolicy.REQUIRE, ["case-1"], "history", None),
    ],
)
def test_history_policy_is_explicit(policy, matches, source, warning) -> None:
    decision = resolve_history_policy(policy, matches)

    assert decision.source == source
    if warning is None:
        assert decision.warning is None
    else:
        assert decision.warning is not None
        assert warning in decision.warning


def test_required_history_without_match_fails() -> None:
    with pytest.raises(AdsorptionGateError, match="required"):
        resolve_history_policy(HistoryPolicy.REQUIRE, [])


def test_case_query_filters_status_completeness_and_anchor() -> None:
    records = [
        CaseRecord(
            case_id="case-good",
            revision_id="rev-2",
            status="eligible",
            index_revision=2,
            completeness=1.0,
            features={"anchor_element": "O", "surface_side": "top"},
        ),
        CaseRecord(
            case_id="case-draft",
            revision_id="rev-1",
            status="draft",
            index_revision=1,
            completeness=1.0,
            features={"anchor_element": "O", "surface_side": "top"},
        ),
    ]

    decision = query_history(
        records,
        CaseQuery(anchor_element="O", surface_side="top", min_completeness=0.9),
        HistoryPolicy.PREFER,
    )

    assert decision.source == "history"
    assert decision.match_ids == ["case-good"]


def test_required_case_query_fails_when_required_component_does_not_match() -> None:
    record = CaseRecord(
        case_id="case-1",
        revision_id="rev-1",
        status="eligible",
        index_revision=1,
        completeness=1.0,
        features={"anchor_element": "H"},
    )

    with pytest.raises(AdsorptionGateError, match="required"):
        query_history(
            [record],
            CaseQuery(anchor_element="O", min_completeness=0.9),
            HistoryPolicy.REQUIRE,
        )


def test_revision_import_output_cannot_escape_workspace(tmp_path) -> None:
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    for name in ("parent.POSCAR", "child.POSCAR", "revision.json"):
        (inputs / name).write_text("placeholder", encoding="utf-8")
    adapter = MatGenAdapter(tmp_path)
    request = RevisionImportRequest(
        parent_ref="inputs/parent.POSCAR",
        child_ref="inputs/child.POSCAR",
        sidecar_ref="inputs/revision.json",
        output_root="../outside",
    )

    with pytest.raises(ValueError, match="workspace"):
        adapter.import_revision(request)
