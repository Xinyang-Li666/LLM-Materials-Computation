from __future__ import annotations

import os
from pathlib import Path

from scientific_reasoning.knowledge.index import KnowledgeIndex
from scientific_reasoning.models import SourceType


def test_incremental_refresh_and_forced_hash_validation(tmp_path: Path) -> None:
    root = tmp_path / "knowledge"
    page = root / "concepts" / "page.md"
    page.parent.mkdir(parents=True)
    page.write_text("# Topic\nalpha mechanism", encoding="utf-8")
    index_path = tmp_path / "index.sqlite3"
    index = KnowledgeIndex((root,), index_path)

    first = index.refresh()
    second = index.refresh()
    original = page.stat()
    page.write_text("# Topic\nbeta  mechanism", encoding="utf-8")
    os.utime(page, ns=(original.st_atime_ns, original.st_mtime_ns))
    skipped = index.refresh()
    forced = index.refresh(force=True)
    result = index.search(
        "beta mechanism",
        topic_paths=(".",),
        allowed_source_types=(SourceType.KNOWLEDGE_CONCEPT,),
        top_k=3,
        max_chunks=3,
        max_characters=200,
    )

    assert (first.updated, second.unchanged) == (1, 1)
    assert skipped.unchanged == 1
    assert forced.updated == 1
    assert result.hits


def test_deleted_index_rebuilds_from_source_pages(tmp_path: Path) -> None:
    root = tmp_path / "knowledge"
    page = root / "concepts" / "page.md"
    page.parent.mkdir(parents=True)
    page.write_text("# Topic\nrebuildable knowledge", encoding="utf-8")
    path = tmp_path / "index.sqlite3"
    KnowledgeIndex((root,), path).refresh()
    path.unlink()

    rebuilt = KnowledgeIndex((root,), path)
    report = rebuilt.refresh()

    assert report.updated == 1
    assert path.is_file()


def test_corrupt_index_is_quarantined_and_rebuilt(tmp_path: Path) -> None:
    root = tmp_path / "knowledge"
    page = root / "concepts" / "page.md"
    page.parent.mkdir(parents=True)
    page.write_text("# Topic\nrecoverable index", encoding="utf-8")
    path = tmp_path / "index.sqlite3"
    path.write_bytes(b"not a sqlite database")

    index = KnowledgeIndex((root,), path)
    report = index.refresh()

    assert report.updated == 1
    assert path.is_file()
    assert tuple(tmp_path.glob("index.sqlite3.corrupt-*"))
