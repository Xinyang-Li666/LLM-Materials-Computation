from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest
from scientific_reasoning.knowledge.backend import LocalKnowledgeBackend
from scientific_reasoning.models import (
    KnowledgeScope,
    PublicationScope,
    SourceType,
)


def tree_hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_configured_scicrucible_wiki_is_searchable_and_unchanged() -> None:
    configured = os.environ.get("LLM_MC_SCICRUCIBLE_WIKI", "").strip()
    if not configured:
        pytest.skip("LLM_MC_SCICRUCIBLE_WIKI is not configured")
    root = Path(configured)
    if not root.is_dir():
        pytest.skip("configured SciCrucible wiki is unavailable")
    before = tree_hashes(root)
    scope = KnowledgeScope(
        project_id="live-readonly",
        topic_paths=("超高温陶瓷",),
        allowed_source_types=(SourceType.KNOWLEDGE_LITERATURE,),
        allow_external_llm=False,
        allow_full_text_external=False,
        publication_scope=PublicationScope.PRIVATE_RESEARCH,
    )

    hits = LocalKnowledgeBackend((root,)).search(
        "Dai2025 TMC 通用深度势",
        scope,
        limit=10,
    )

    assert any("Dai2025" in hit.page_id for hit in hits)
    selected = next(hit for hit in hits if "Dai2025" in hit.page_id)
    assert selected.title
    assert selected.locator.startswith("knowledge://")
    assert selected.content_hash
    assert tree_hashes(root) == before
