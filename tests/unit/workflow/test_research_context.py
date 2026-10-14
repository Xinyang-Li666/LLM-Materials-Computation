from pathlib import Path

import pytest
from llm_materials.config.models import ResearchCollaborationMode
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.research_context import ResearchContext, ResearchContextService


def context(markdown: str = "## Current decision\nKeep two candidates.") -> ResearchContext:
    return ResearchContext(
        objective="Identify a low thermal conductivity candidate",
        collaboration_mode=ResearchCollaborationMode.COLLABORATIVE,
        progress_markdown=markdown,
        report_refs=("reports/stage-1.md",),
    )


def test_context_is_versioned_idempotent_and_keeps_history(tmp_path: Path) -> None:
    service = ResearchContextService(StorageLayout(tmp_path))

    first = service.update("perovskite", context(), expected_version=0)
    repeated = service.update("perovskite", context(), expected_version=1)
    second = service.update(
        "perovskite", context("## New evidence\nCandidate B remains provisional."),
        expected_version=1,
    )

    assert first.artifact.version == repeated.artifact.version == 1
    assert second.artifact.version == 2
    assert service.read("perovskite", 1) == first.artifact
    assert service.read("perovskite").version == 2


def test_stale_context_update_conflicts_without_overwriting(tmp_path: Path) -> None:
    service = ResearchContextService(StorageLayout(tmp_path))
    first = service.update("perovskite", context(), expected_version=0)

    with pytest.raises(ValueError, match="stale research context version"):
        service.update("perovskite", context("Changed."), expected_version=0)

    assert service.read("perovskite") == first.artifact


def test_context_rejects_unsafe_project_ids_and_empty_content(tmp_path: Path) -> None:
    service = ResearchContextService(StorageLayout(tmp_path))
    with pytest.raises(ValueError, match="safe filesystem identifier"):
        service.read("../outside")
    with pytest.raises(ValueError):
        ResearchContext(objective="Goal", progress_markdown=" ")


def test_context_preserves_existing_user_mirror(tmp_path: Path) -> None:
    service = ResearchContextService(StorageLayout(tmp_path))
    project_dir = tmp_path / "projects" / "perovskite"
    project_dir.mkdir(parents=True)
    mirror = project_dir / "research-progress.md"
    mirror.write_text("User-authored notes", encoding="utf-8")

    result = service.update("perovskite", context(), expected_version=0)

    assert result.mirror_status == "preserved_user_file"
    assert mirror.read_text(encoding="utf-8") == "User-authored notes"
    assert service.read("perovskite").version == 1


def test_context_update_preserves_saved_mode_unless_explicitly_cleared(
    tmp_path: Path,
) -> None:
    service = ResearchContextService(StorageLayout(tmp_path))
    service.update("perovskite", context(), expected_version=0)
    omitted = ResearchContext(
        objective="Identify a low thermal conductivity candidate",
        progress_markdown="New stage evidence.",
    )

    kept = service.update("perovskite", omitted, expected_version=1)
    cleared = service.update(
        "perovskite",
        ResearchContext(
            objective="Identify a low thermal conductivity candidate",
            collaboration_mode=None,
            progress_markdown="Use configured default for the next stage.",
        ),
        expected_version=2,
    )

    assert kept.artifact.content["collaboration_mode"] == "collaborative"
    assert cleared.artifact.content["collaboration_mode"] is None
