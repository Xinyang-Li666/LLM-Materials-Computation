from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from scientific_reasoning.evidence import authorize_evidence_use
from scientific_reasoning.models import (
    AccessScope,
    AcquisitionMethod,
    ContentKind,
    EvidenceLicense,
    EvidenceRef,
    EvidenceUse,
    KnowledgeScope,
    PublicationScope,
    RedistributionPolicy,
    SourceType,
)

NOW = datetime(2026, 9, 16, tzinfo=UTC)


def private_user_paper() -> EvidenceRef:
    return EvidenceRef(
        evidence_id="evidence-user-paper",
        project_id="study-hfc-elastic",
        source_type=SourceType.USER_DOCUMENT,
        title="User-provided paper",
        locator="artifact://private/paper-001",
        content_hash="a" * 64,
        license=EvidenceLicense(
            identifier="unknown-user-supplied",
            redistribution=RedistributionPolicy.PROHIBITED,
        ),
        access_scope=AccessScope.PROJECT_PRIVATE,
        content_kind=ContentKind.FULL_TEXT,
        acquisition_method=AcquisitionMethod.USER_PROVIDED,
        allow_external_processing=False,
        excerpt_ref="artifact://private/paper-001#approved-excerpt",
        retrieved_at=NOW,
    )


def private_scope(**overrides: object) -> KnowledgeScope:
    values = {
        "project_id": "study-hfc-elastic",
        "topic_paths": ("ultra-high-temperature-ceramics/elasticity",),
        "allowed_source_types": (
            SourceType.USER_DOCUMENT,
            SourceType.OFFICIAL_MANUAL,
            SourceType.OPEN_METADATA,
        ),
        "allow_external_llm": False,
        "allow_full_text_external": False,
        "publication_scope": PublicationScope.PRIVATE_RESEARCH,
    }
    values.update(overrides)
    return KnowledgeScope.model_validate(values)


def test_user_provided_full_text_is_local_only_by_default() -> None:
    evidence = private_user_paper()
    scope = private_scope()

    assert authorize_evidence_use(evidence, scope, EvidenceUse.LOCAL_REASONING).allowed is True
    external = authorize_evidence_use(evidence, scope, EvidenceUse.EXTERNAL_LLM)
    publication = authorize_evidence_use(evidence, scope, EvidenceUse.PUBLICATION)

    assert external.allowed is False
    assert "EXTERNAL_LLM_NOT_ALLOWED" in external.failure_codes
    assert publication.allowed is False
    assert "REDISTRIBUTION_PROHIBITED" in publication.failure_codes


def test_open_official_manual_can_be_auto_acquired_and_published() -> None:
    evidence = EvidenceRef(
        evidence_id="lammps-manual-fix-npt",
        project_id=None,
        source_type=SourceType.OFFICIAL_MANUAL,
        title="LAMMPS fix npt documentation",
        locator="https://docs.lammps.org/fix_nh.html",
        content_hash="b" * 64,
        license=EvidenceLicense(
            identifier="GPL-2.0-or-later",
            redistribution=RedistributionPolicy.ALLOWED_WITH_ATTRIBUTION,
        ),
        access_scope=AccessScope.PUBLIC,
        content_kind=ContentKind.FULL_TEXT,
        acquisition_method=AcquisitionMethod.AUTO_OPEN_ACCESS,
        allow_external_processing=True,
        excerpt_ref="https://docs.lammps.org/fix_nh.html#description",
        retrieved_at=NOW,
    )
    scope = private_scope(
        allow_external_llm=True,
        allow_full_text_external=True,
        publication_scope=PublicationScope.PUBLIC_RELEASE,
    )

    assert authorize_evidence_use(evidence, scope, EvidenceUse.EXTERNAL_LLM).allowed is True
    assert authorize_evidence_use(evidence, scope, EvidenceUse.PUBLICATION).allowed is True


def test_automatic_full_text_requires_open_access_and_metadata_remains_allowed() -> None:
    with pytest.raises(ValidationError, match="automatic full-text acquisition"):
        EvidenceRef(
            **private_user_paper().model_dump(
                exclude={"acquisition_method", "access_scope", "source_type"}
            ),
            source_type=SourceType.PUBLISHED_PAPER,
            access_scope=AccessScope.PROJECT_PRIVATE,
            acquisition_method=AcquisitionMethod.AUTO_METADATA,
        )

    metadata = EvidenceRef(
        evidence_id="doi-metadata",
        project_id=None,
        source_type=SourceType.OPEN_METADATA,
        title="DOI metadata record",
        locator="https://api.openalex.org/works/doi:10.0000/example",
        content_hash="c" * 64,
        license=EvidenceLicense(
            identifier="CC0-1.0",
            redistribution=RedistributionPolicy.ALLOWED,
        ),
        access_scope=AccessScope.PUBLIC,
        content_kind=ContentKind.METADATA,
        acquisition_method=AcquisitionMethod.AUTO_METADATA,
        allow_external_processing=True,
        excerpt_ref=None,
        retrieved_at=NOW,
    )

    assert metadata.acquisition_method is AcquisitionMethod.AUTO_METADATA


def test_scope_and_evidence_permissions_must_both_allow_external_full_text() -> None:
    with pytest.raises(ValidationError, match="full-text external access requires external LLM"):
        private_scope(allow_full_text_external=True)

    scope = private_scope(allow_external_llm=True, allow_full_text_external=True)
    decision = authorize_evidence_use(private_user_paper(), scope, EvidenceUse.EXTERNAL_LLM)

    assert decision.allowed is False
    assert decision.failure_codes == ("EVIDENCE_EXTERNAL_PROCESSING_PROHIBITED",)


def test_project_and_source_scope_mismatch_are_denied() -> None:
    wrong_project = private_scope(project_id="different-project")
    disallowed_source = private_scope(allowed_source_types=(SourceType.OFFICIAL_MANUAL,))

    assert authorize_evidence_use(
        private_user_paper(), wrong_project, EvidenceUse.LOCAL_REASONING
    ).failure_codes == ("PROJECT_SCOPE_MISMATCH",)
    assert authorize_evidence_use(
        private_user_paper(), disallowed_source, EvidenceUse.LOCAL_REASONING
    ).failure_codes == ("SOURCE_TYPE_NOT_ALLOWED",)


def test_knowledge_paths_are_relative_and_public_full_text_needs_redistribution_rights() -> None:
    with pytest.raises(ValidationError, match="relative POSIX"):
        private_scope(topic_paths=("../private",))

    payload = private_user_paper().model_dump()
    payload.update(
        {
            "project_id": None,
            "access_scope": AccessScope.PUBLIC,
            "acquisition_method": AcquisitionMethod.AUTO_OPEN_ACCESS,
            "source_type": SourceType.PUBLISHED_PAPER,
        }
    )
    with pytest.raises(ValidationError, match="redistribution permission"):
        EvidenceRef.model_validate(payload)
