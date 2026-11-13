from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from llm_materials.config.models import CodexConfig, ReasoningEffort
from llm_materials.routing.approval import (
    ModelOverrideApproval,
    ModelOverrideProposal,
    ModelOverrideStore,
    OverrideApprovalError,
    authorize_override,
)
from llm_materials.routing.codex_policy import CodexModelPolicy, ScientificRole
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.artifacts import ResearchArtifactStore


def proposal(*, effort: ReasoningEffort = ReasoningEffort.HIGH) -> ModelOverrideProposal:
    policy = CodexModelPolicy(CodexConfig())
    original = policy.resolve(ScientificRole.RESEARCH_PLANNING)
    proposed = policy.resolve(ScientificRole.RESEARCH_PLANNING, requested_effort=effort)
    return ModelOverrideProposal.create(
        project_id="project-1",
        task_id="planning-1",
        phase="design",
        config_hash="a" * 64,
        original_route=original,
        proposed_route=proposed,
        reason="user requested deeper reasoning",
        impact="higher cost and latency",
        scope="task",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


def approval(item: ModelOverrideProposal) -> ModelOverrideApproval:
    return ModelOverrideApproval(
        proposal_hash=item.proposal_hash,
        project_id=item.project_id,
        task_id=item.task_id,
        config_hash=item.config_hash,
        actor="researcher",
        approved_at=datetime.now(UTC),
    )


def test_override_requires_exact_unexpired_approval() -> None:
    item = proposal()
    with pytest.raises(OverrideApprovalError, match="MODEL_OVERRIDE_APPROVAL_REQUIRED"):
        authorize_override(item, None, config_hash="a" * 64, task_id="planning-1")

    route = authorize_override(item, approval(item), config_hash="a" * 64, task_id="planning-1")
    assert route.desired_effort is ReasoningEffort.HIGH
    assert route.actual_effort is None


@pytest.mark.parametrize(
    "change",
    ["config", "task", "proposal", "expired"],
)
def test_stale_or_mismatched_approval_is_rejected(change: str) -> None:
    item = proposal(effort=ReasoningEffort.LOW)
    accepted = approval(item)
    config_hash = "a" * 64
    task_id = "planning-1"
    now = datetime.now(UTC)
    if change == "config":
        config_hash = "b" * 64
    elif change == "task":
        task_id = "other"
    elif change == "proposal":
        accepted = accepted.model_copy(update={"proposal_hash": "c" * 64})
    else:
        now = item.expires_at + timedelta(seconds=1)

    with pytest.raises(OverrideApprovalError):
        authorize_override(item, accepted, config_hash=config_hash, task_id=task_id, now=now)


def test_override_artifact_store_is_idempotent(tmp_path: Path) -> None:
    item = proposal()
    store = ModelOverrideStore(ResearchArtifactStore(StorageLayout(tmp_path)))
    accepted = approval(item)

    first = store.persist(item, accepted)
    second = store.persist(item, accepted)

    assert first.content_hash == second.content_hash
    assert first.version == second.version
