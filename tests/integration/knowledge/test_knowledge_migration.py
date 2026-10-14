from __future__ import annotations

import json
from pathlib import Path

import pytest
from scientific_reasoning.knowledge.migration import apply_migration, plan_migration


def test_dry_run_and_apply_are_non_destructive_and_idempotent(tmp_path: Path) -> None:
    source = tmp_path / "old"
    target = tmp_path / "new"
    source.mkdir()
    markdown = source / "notes.md"
    legacy = source / "legacy.json"
    markdown.write_text("# Human note\nKeep me here.", encoding="utf-8")
    legacy.write_text(
        '{"title":"Diffusion","summary":"MSD yields D."}', encoding="utf-8"
    )
    before = {path: path.read_bytes() for path in (markdown, legacy)}

    plan = plan_migration(source, target)
    first = apply_migration(plan)
    second = apply_migration(plan)

    assert first.converted == 1 and first.preserved == 1
    assert second.converted == 0 and second.skipped == 1
    assert {path: path.read_bytes() for path in before} == before
    converted = next((target / "pages").rglob("current.md"))
    text = converted.read_text(encoding="utf-8")
    assert "MSD yields D." in text
    assert "execution_parameters_approved: false" in text


def test_apply_rejects_stale_source_and_does_not_overwrite_target(tmp_path: Path) -> None:
    source = tmp_path / "old"
    target = tmp_path / "new"
    source.mkdir()
    legacy = source / "legacy.json"
    legacy.write_text('{"title":"A","summary":"one"}', encoding="utf-8")
    plan = plan_migration(source, target)
    legacy.write_text('{"title":"A","summary":"two"}', encoding="utf-8")

    stale = apply_migration(plan)

    assert stale.converted == 0
    assert stale.conflicts and not (target / "pages").exists()


def test_incompatible_manifest_blocks_writes_with_recovery_message(tmp_path: Path) -> None:
    source = tmp_path / "old"
    target = tmp_path / "new"
    source.mkdir()
    (source / "legacy.json").write_text('{"title":"A"}', encoding="utf-8")
    target.mkdir()
    (target / "migration-manifest.json").write_text(
        json.dumps({"version": 99, "applied": {}}), encoding="utf-8"
    )

    with pytest.raises(ValueError, match="read-only recovery"):
        apply_migration(plan_migration(source, target))
