from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from llm_materials.analysis.inputs import ArtifactInspection, validate_input_integrity
from llm_materials.analysis.io import sha256_file
from llm_materials.analysis.models import (
    AnalysisRecord,
    AnalysisRequest,
    ClaimLevel,
    GateStatus,
    ScientificClaim,
    TerminalStatus,
    UnitSystem,
    VolumeDefinition,
)
from llm_materials.analysis.units import convert_quantity
from pydantic import ValidationError

ARTIFACT = "artifact://run-elastic-001/stress.csv"


def test_artifact_hash_is_computed_from_exact_bytes(tmp_path: Path) -> None:
    artifact = tmp_path / "stress.csv"
    artifact.write_bytes(b"step,pxx\n0,-100\n")

    assert sha256_file(artifact) == (
        "71b216301a6702de3c9ee5660dd9afe13b73114464a74b465ac9f9024f7a7b52"
    )


def request(**overrides: object) -> AnalysisRequest:
    data: dict[str, object] = {
        "analysis_id": "analysis-elastic-001",
        "study_id": "study-hfc-elastic",
        "property_kind": "elastic",
        "run_refs": ("run://elastic-001",),
        "artifact_refs": (ARTIFACT,),
        "artifact_hashes": {ARTIFACT: "a" * 64},
        "recipe_ref": "recipe://elastic-finite-strain/v1",
        "parameters": {"strain_levels": [-0.005, 0.005]},
        "unit_system": UnitSystem(
            time="ps",
            length="angstrom",
            energy="eV",
            pressure="bar",
            volume="angstrom^3",
        ),
        "volume_definition": VolumeDefinition(
            method="cell_determinant",
            source_ref="artifact://run-elastic-001/cell.json",
        ),
        "output_root": "analysis/analysis-elastic-001",
    }
    data.update(overrides)
    return AnalysisRequest.model_validate(data)


def inspection(**overrides: object) -> ArtifactInspection:
    data: dict[str, object] = {
        "artifact_ref": ARTIFACT,
        "observed_hash": "a" * 64,
        "frame_times": (0.0, 0.5, 1.0),
        "time_unit": "ps",
        "expected_frame_count": 3,
        "truncated": False,
    }
    data.update(overrides)
    return ArtifactInspection.model_validate(data)


def test_request_binds_exact_artifact_hashes_and_relative_output() -> None:
    item = request()

    assert set(item.artifact_refs) == set(item.artifact_hashes)
    with pytest.raises(ValidationError, match="artifact hash keys"):
        request(artifact_hashes={"artifact://other/file": "b" * 64})
    with pytest.raises(ValidationError, match="relative POSIX"):
        request(output_root="../outside")
    with pytest.raises(ValidationError, match="non-finite"):
        request(parameters={"temperature_K": float("nan")})


@pytest.mark.parametrize(
    ("value", "unit", "dimension", "expected_value", "expected_unit"),
    [
        (1.0, "fs", "time", 0.001, "ps"),
        (1.0, "nm", "length", 10.0, "angstrom"),
        (1.602176634e-19, "J", "energy", 1.0, "eV"),
        (1.0, "nm^3", "volume", 1000.0, "angstrom^3"),
        (10_000.0, "bar", "pressure", 1.0, "GPa"),
    ],
)
def test_unit_conversion_preserves_raw_and_standard_values(
    value: float,
    unit: str,
    dimension: str,
    expected_value: float,
    expected_unit: str,
) -> None:
    converted = convert_quantity(value, unit=unit, dimension=dimension)

    assert converted.raw_value == value
    assert converted.raw_unit == unit
    assert converted.standard_value == pytest.approx(expected_value)
    assert converted.standard_unit == expected_unit


def test_unknown_unit_and_undefined_volume_are_rejected() -> None:
    with pytest.raises(ValueError, match="unsupported"):
        convert_quantity(1.0, unit="metal", dimension="energy")
    with pytest.raises(ValidationError, match="method"):
        VolumeDefinition.model_validate(
            {"method": "unspecified", "source_ref": "artifact://cell"}
        )


def test_complete_monotonic_input_passes_integrity_gate() -> None:
    gate = validate_input_integrity(request(), (inspection(),))

    assert gate.status is GateStatus.PASSED
    assert gate.recommended_terminal_status is None
    assert gate.metrics["artifact_count"] == 1
    assert gate.metrics["frame_count"] == 3
    assert not gate.failure_codes


@pytest.mark.parametrize(
    ("evidence", "failure_code"),
    [
        ((), "MISSING_ARTIFACT"),
        ((inspection(truncated=True),), "TRUNCATED_ARTIFACT"),
        ((inspection(expected_frame_count=4),), "MISSING_FRAMES"),
    ],
)
def test_missing_or_truncated_input_is_inconclusive_without_zero_fill(
    evidence: tuple[ArtifactInspection, ...], failure_code: str
) -> None:
    gate = validate_input_integrity(request(), evidence)

    assert gate.status is GateStatus.INCONCLUSIVE
    assert gate.recommended_terminal_status is TerminalStatus.INCONCLUSIVE
    assert failure_code in gate.failure_codes
    assert "value" not in gate.metrics


@pytest.mark.parametrize(
    ("evidence", "failure_code"),
    [
        ((inspection(observed_hash="b" * 64),), "ARTIFACT_HASH_MISMATCH"),
        ((inspection(frame_times=(0.0, 1.0, 0.5)),), "NON_MONOTONIC_TIME_AXIS"),
    ],
)
def test_corrupt_hash_or_time_axis_fails_with_diagnosis(
    evidence: tuple[ArtifactInspection, ...], failure_code: str
) -> None:
    gate = validate_input_integrity(request(), evidence)

    assert gate.status is GateStatus.FAILED
    assert gate.recommended_terminal_status is TerminalStatus.FAILED_WITH_DIAGNOSIS
    assert failure_code in gate.failure_codes


def test_verified_record_requires_passed_gates_and_consistent_timestamps() -> None:
    gate = validate_input_integrity(request(), (inspection(),))
    claim = ScientificClaim(
        claim_id="claim-bulk-modulus",
        claim_type="bulk_modulus",
        level=ClaimLevel.VERIFIED,
        statement="The fitted Hill bulk modulus is 250 GPa.",
        value=250.0,
        unit="GPa",
        uncertainty=3.0,
        conditions={"temperature_K": 0.0, "pressure_GPa": 0.0},
        evidence_refs=(ARTIFACT,),
        limitations=("Finite-strain fit within the registered strain range.",),
    )
    started = datetime.now(UTC)
    record = AnalysisRecord.create(
        analysis_id="analysis-elastic-001",
        analyzer_version="elastic-analyzer-v1",
        input_hashes={ARTIFACT: "a" * 64},
        parameters={"strain_levels": [-0.005, 0.005]},
        statistics={"fit_residual": 1.0e-5},
        quality_gates=(gate,),
        claims=(claim,),
        terminal_status=TerminalStatus.VERIFIED_RESULT,
        artifact_refs=(ARTIFACT,),
        started_at=started,
        completed_at=started + timedelta(seconds=1),
    )

    assert len(record.content_hash) == 64
    with pytest.raises(ValidationError, match="completed_at"):
        AnalysisRecord.create(
            **record.model_dump(exclude={"content_hash", "completed_at"}),
            completed_at=started - timedelta(seconds=1),
        )


def test_inconclusive_record_cannot_publish_verified_claim() -> None:
    gate = validate_input_integrity(request(), ())
    started = datetime.now(UTC)

    with pytest.raises(ValidationError, match="verified claim"):
        AnalysisRecord.create(
            analysis_id="analysis-elastic-001",
            analyzer_version="elastic-analyzer-v1",
            input_hashes={ARTIFACT: "a" * 64},
            parameters={},
            statistics={},
            quality_gates=(gate,),
            claims=(
                ScientificClaim(
                    claim_id="invalid-claim",
                    claim_type="bulk_modulus",
                    level=ClaimLevel.VERIFIED,
                    statement="An invalid verified result.",
                    value=0.0,
                    unit="GPa",
                    uncertainty=0.0,
                    conditions={},
                    evidence_refs=(ARTIFACT,),
                    limitations=(),
                ),
            ),
            terminal_status=TerminalStatus.INCONCLUSIVE,
            artifact_refs=(ARTIFACT,),
            started_at=started,
            completed_at=started,
        )
