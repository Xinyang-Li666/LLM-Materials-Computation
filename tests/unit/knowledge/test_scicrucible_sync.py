from __future__ import annotations

from pathlib import Path

import pytest
from scientific_reasoning.knowledge.sync import (
    KnowledgeSyncAction,
    StaleSyncPlanError,
    apply_scicrucible_sync,
    plan_scicrucible_sync,
)


def write_note(root: Path, relative: str, body: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def test_sync_add_update_conflict_orphan_and_idempotence(tmp_path: Path) -> None:
    source = tmp_path / "source"
    target = tmp_path / "target"
    note = write_note(source, "methods/elastic.md", "---\ndocument_id: elastic\n---\nv1")

    first = plan_scicrucible_sync(source, target, config_hash="a" * 64)
    assert first.items[0].action is KnowledgeSyncAction.ADD
    applied = apply_scicrucible_sync(first)
    assert applied.applied == 1
    assert (target / "methods" / "elastic.md").read_text(encoding="utf-8").endswith("v1")

    repeated = plan_scicrucible_sync(source, target, config_hash="a" * 64)
    assert repeated.items[0].action is KnowledgeSyncAction.UNCHANGED
    assert apply_scicrucible_sync(repeated).applied == 0

    note.write_text("---\ndocument_id: elastic\n---\nv2", encoding="utf-8")
    update = plan_scicrucible_sync(source, target, config_hash="a" * 64)
    assert update.items[0].action is KnowledgeSyncAction.UPDATE
    apply_scicrucible_sync(update)
    assert (target / "methods" / "elastic.md").read_text(encoding="utf-8").endswith("v2")

    (target / "methods" / "elastic.md").write_text("human edit", encoding="utf-8")
    note.write_text("---\ndocument_id: elastic\n---\nv3", encoding="utf-8")
    conflict = plan_scicrucible_sync(source, target, config_hash="a" * 64)
    assert conflict.items[0].action is KnowledgeSyncAction.CANDIDATE
    apply_scicrucible_sync(conflict)
    assert (target / "methods" / "elastic.md").read_text(encoding="utf-8") == "human edit"
    assert tuple((target / ".candidates").rglob("*.candidate"))

    note.unlink()
    orphan = plan_scicrucible_sync(source, target, config_hash="a" * 64)
    assert orphan.items[0].action is KnowledgeSyncAction.ORPHAN
    apply_scicrucible_sync(orphan)
    assert (target / "methods" / "elastic.md").exists()


def test_sync_rejects_stale_plan_and_does_not_touch_source(tmp_path: Path) -> None:
    source = tmp_path / "source"
    target = tmp_path / "target"
    note = write_note(source, "note.md", "# stable")
    before = note.read_bytes()
    plan = plan_scicrucible_sync(source, target, config_hash="b" * 64)
    note.write_text("# changed after plan", encoding="utf-8")

    with pytest.raises(StaleSyncPlanError, match="STALE_SYNC_PLAN"):
        apply_scicrucible_sync(plan)
    assert note.read_text(encoding="utf-8") == "# changed after plan"
    assert before != note.read_bytes()


def test_sync_marks_disallowed_and_duplicate_documents_invalid(tmp_path: Path) -> None:
    source = tmp_path / "source"
    target = tmp_path / "target"
    write_note(source, "a.md", "---\ndocument_id: duplicate\n---\na")
    write_note(source, "b.md", "---\ndocument_id: duplicate\n---\nb")
    write_note(source, "paper.pdf", "not copied")
    write_note(source, "id_rsa", "secret")

    plan = plan_scicrucible_sync(source, target, config_hash="c" * 64)

    assert all(item.action is KnowledgeSyncAction.INVALID for item in plan.items)
    assert apply_scicrucible_sync(plan).applied == 0
