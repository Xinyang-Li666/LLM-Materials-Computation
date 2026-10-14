import json
from pathlib import Path

from llm_materials.analysis.benchmarks import evaluate_elastic_baseline_file
from llm_materials.analysis.models import TerminalStatus

FIXTURE = Path(__file__).with_name("fixtures") / "elastic_baselines.json"
EVIDENCE_MANIFEST = (
    Path(__file__).parents[3] / "examples" / "analysis" / "elastic-dp-evidence-manifest.json"
)


def test_public_elastic_baselines_have_sources_tolerances_and_expected_paths() -> None:
    summary = evaluate_elastic_baseline_file(FIXTURE)

    assert summary.benchmark_version == "elastic-public-v1"
    assert summary.total_cases == 5
    assert summary.true_accepts == 2
    assert summary.true_rejects == 3
    assert summary.false_accepts == 0
    assert summary.false_rejects == 0
    assert summary.numeric_failures == 0
    assert summary.passed is True
    assert {outcome.terminal_status for outcome in summary.outcomes} == {
        TerminalStatus.VERIFIED_RESULT,
        TerminalStatus.PROVISIONAL_RESULT,
        TerminalStatus.INCONCLUSIVE,
    }


def test_boundary_case_is_not_falsely_rejected_and_unstable_case_is_not_accepted() -> None:
    summary = evaluate_elastic_baseline_file(FIXTURE)
    by_id = {outcome.case_id: outcome for outcome in summary.outcomes}

    boundary = by_id["near-born-boundary-stable"]
    assert boundary.expected_trusted is True
    assert boundary.actual_trusted is True
    assert boundary.maximum_absolute_metric_error < 1e-6

    unstable = by_id["negative-shear-unstable"]
    assert unstable.expected_trusted is False
    assert unstable.actual_trusted is False
    assert "MECHANICALLY_UNSTABLE" in unstable.failure_codes


def test_nonlinear_and_incomplete_inputs_have_explicit_failure_evidence() -> None:
    summary = evaluate_elastic_baseline_file(FIXTURE)
    by_id = {outcome.case_id: outcome for outcome in summary.outcomes}

    assert "NONLINEAR_RESPONSE" in by_id["nonlinear-response"].failure_codes
    assert by_id["missing-shear-mode"].terminal_status is TerminalStatus.INCONCLUSIVE
    assert "MISSING_STRAIN_MODE" in by_id["missing-shear-mode"].failure_codes


def test_restricted_dp_evidence_manifest_does_not_claim_deferred_server_results() -> None:
    manifest = json.loads(EVIDENCE_MANIFEST.read_text(encoding="utf-8"))

    assert manifest["manifest_version"] == "elastic-dp-evidence-v1"
    assert manifest["access_policy"] == "restricted-user-supplied"
    assert manifest["server_validation_status"] == "deferred_by_user"
    assert manifest["evidence_entries"] == []
    assert manifest["pending_requirements"] == [
        "user-approved elastic production run",
        "exact DP model hash and type map",
        "input/output hashes and DPDispatcher attempt identifier",
        "human-reviewed comparison tolerance",
    ]
