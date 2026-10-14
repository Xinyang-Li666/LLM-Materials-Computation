from datetime import UTC, datetime
from pathlib import Path

import pytest
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.web_evidence import (
    EvidenceGrade,
    EvidenceOrigin,
    WebEvidencePacket,
    WebEvidenceStore,
    can_support_formal_conclusion,
)
from pydantic import ValidationError

NOW = datetime(2026, 9, 17, tzinfo=UTC)


def packet(*, content_hash: str = "a" * 64) -> WebEvidencePacket:
    return WebEvidencePacket(
        evidence_id="web-1",
        origin=EvidenceOrigin.WEB_RETRIEVAL,
        url="https://docs.lammps.org/fix_nh.html",
        title="LAMMPS fix npt manual",
        accessed_at=NOW,
        summary="Official command semantics.",
        minimal_excerpt="Tdamp is specified in time units.",
        content_hash=content_hash,
        grade=EvidenceGrade.A,
        retrieval_purpose="Verify fix npt parameter semantics.",
    )


def test_web_packet_requires_traceability_and_retrieval_purpose() -> None:
    value = packet()
    assert value.url and value.retrieval_purpose

    with pytest.raises(ValidationError):
        WebEvidencePacket(
            evidence_id="bad",
            origin=EvidenceOrigin.WEB_RETRIEVAL,
            url=None,
            title="Missing URL",
            accessed_at=NOW,
            summary="summary",
            minimal_excerpt="excerpt",
            content_hash="a" * 64,
            grade=EvidenceGrade.A,
            retrieval_purpose="purpose",
        )


def test_same_url_and_content_is_idempotent_while_changed_content_versions(
    tmp_path: Path,
) -> None:
    store = WebEvidenceStore(StorageLayout(tmp_path))
    first = store.add("project-1", packet())
    repeated = store.add("project-1", packet())
    changed = store.add("project-1", packet(content_hash="b" * 64))

    assert repeated == first
    assert first.version == 1
    assert changed.version == 2
    assert first.path.is_file() and changed.path.is_file()


def test_model_prior_without_url_is_forced_to_grade_d() -> None:
    prior = WebEvidencePacket(
        evidence_id="prior-1",
        origin=EvidenceOrigin.MODEL_PRIOR,
        url=None,
        title="Model prior",
        accessed_at=NOW,
        summary="A hypothesis from model prior knowledge.",
        minimal_excerpt="Not externally retrieved.",
        content_hash="c" * 64,
        grade=EvidenceGrade.D,
        retrieval_purpose="Generate a hypothesis for later verification.",
    )
    assert prior.grade is EvidenceGrade.D

    with pytest.raises(ValidationError, match="grade D"):
        prior.model_validate({**prior.model_dump(), "grade": "B"})


def test_grade_d_alone_cannot_support_formal_conclusion() -> None:
    prior = WebEvidencePacket(
        evidence_id="prior-1",
        origin=EvidenceOrigin.MODEL_PRIOR,
        url=None,
        title="Model prior",
        accessed_at=NOW,
        summary="hypothesis",
        minimal_excerpt="prior",
        content_hash="c" * 64,
        grade=EvidenceGrade.D,
        retrieval_purpose="hypothesis",
    )

    assert can_support_formal_conclusion((prior,)) is False
    assert can_support_formal_conclusion((prior, packet())) is True
