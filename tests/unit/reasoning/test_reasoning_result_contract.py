from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from scientific_reasoning.models import (
    AccessScope,
    AcquisitionMethod,
    ContentKind,
    EvidenceLicense,
    EvidenceRef,
    EvidenceStatement,
    ReasoningResult,
    RedistributionPolicy,
    SourceType,
)


def evidence(evidence_id: str) -> EvidenceRef:
    return EvidenceRef(
        evidence_id=evidence_id,
        project_id="project-1",
        source_type=SourceType.KNOWLEDGE_METHOD,
        title="Elastic method",
        locator="knowledge://scicrucible/elastic-method",
        content_hash="a" * 64,
        license=EvidenceLicense(
            identifier="local-project-knowledge",
            redistribution=RedistributionPolicy.PROHIBITED,
        ),
        access_scope=AccessScope.PROJECT_PRIVATE,
        content_kind=ContentKind.EXCERPT,
        acquisition_method=AcquisitionMethod.LOCAL_INDEXED,
        allow_external_processing=False,
        excerpt_ref="knowledge://scicrucible/elastic-method#approved-excerpt",
        retrieved_at=datetime(2026, 9, 16, tzinfo=UTC),
    )


def test_reasoning_result_rejects_unbound_statement_evidence() -> None:
    with pytest.raises(ValidationError, match="bound evidence"):
        ReasoningResult(
            result_id="result-1",
            observations=(
                EvidenceStatement(statement="Unsupported", evidence_ids=("missing",)),
            ),
            evidence_refs=(evidence("known"),),
        )


def test_reasoning_result_rejects_duplicate_evidence_ids() -> None:
    with pytest.raises(ValidationError, match="must be unique"):
        ReasoningResult(
            result_id="result-1",
            evidence_refs=(evidence("same"), evidence("same")),
        )
