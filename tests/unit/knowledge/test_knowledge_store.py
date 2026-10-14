from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import pytest
from scientific_reasoning.knowledge.models import (
    EvidenceGrade,
    KnowledgeChunk,
    KnowledgeSource,
    KnowledgeSourceKind,
)
from scientific_reasoning.knowledge.store import KnowledgeStore, UnsafeKnowledgePathError
from scientific_reasoning.models import AccessScope


def source(content: str, *, source_id: str = "source-v1") -> KnowledgeSource:
    return KnowledgeSource(
        source_id=source_id,
        logical_source_id="manual-lammps",
        kind=KnowledgeSourceKind.SOFTWARE_MANUAL,
        title="LAMMPS manual",
        content_hash=sha256(content.encode()).hexdigest(),
        evidence_grade=EvidenceGrade.A,
        access_scope=AccessScope.PUBLIC,
        allow_external_processing=True,
        software="LAMMPS",
        software_version="10Sep2025",
    )


def chunk(item_source: KnowledgeSource, text: str = "fix npt syntax") -> KnowledgeChunk:
    return KnowledgeChunk(
        chunk_id=f"chunk-{item_source.source_id}",
        source_id=item_source.source_id,
        section_path=("fix npt",),
        text=text,
        text_hash=sha256(text.encode()).hexdigest(),
        character_start=0,
        character_end=len(text),
    )


def test_commit_atomically_writes_manifest_chunks_pages_and_cards(tmp_path: Path) -> None:
    item = source("version one")

    result = KnowledgeStore(tmp_path).commit(
        item,
        (chunk(item),),
        pages={"manual/fix-npt.md": "# fix npt"},
        method_cards={"lammps/fix-npt.md": "# Method card"},
    )

    assert result.created is True
    assert result.manifest_path.is_file()
    assert result.chunks_path.is_file()
    assert len(result.page_paths) == 1
    current = result.page_paths[0]
    assert current.name == "current.md"
    assert current.is_file()
    assert list((tmp_path / "revisions").rglob("*.md"))
    assert list((tmp_path / "metadata").rglob("*.json"))
    assert (tmp_path / "method-cards" / result.ingest_id / "lammps" / "fix-npt.md").is_file()
    assert not list(tmp_path.rglob("*.tmp"))


def test_same_hash_is_idempotent_and_new_logical_version_coexists(tmp_path: Path) -> None:
    store = KnowledgeStore(tmp_path)
    first_source = source("version one")
    first = store.commit(first_source, (chunk(first_source),), pages={}, method_cards={})
    duplicate = store.commit(first_source, (chunk(first_source),), pages={}, method_cards={})
    second_source = source("version two", source_id="source-v2")
    second = store.commit(second_source, (chunk(second_source),), pages={}, method_cards={})

    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert duplicate.ingest_id == first.ingest_id
    assert duplicate.created is False
    assert second.ingest_id != first.ingest_id
    assert len(manifest["sources"]) == 2
    assert {entry["source"]["source_id"] for entry in manifest["sources"]} == {
        "source-v1",
        "source-v2",
    }


def test_concurrent_duplicate_commit_has_one_visible_manifest_entry(
    tmp_path: Path,
) -> None:
    item = source("version one")

    def commit() -> bool:
        result = KnowledgeStore(tmp_path).commit(
            item,
            (chunk(item),),
            pages={"manual/fix-npt.md": "# fix npt"},
            method_cards={},
        )
        return result.created

    with ThreadPoolExecutor(max_workers=2) as executor:
        created = list(executor.map(lambda _: commit(), range(2)))

    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert sorted(created) == [False, True]
    assert len(manifest["sources"]) == 1


def test_interrupted_replace_keeps_official_manifest_and_cleans_temp(tmp_path: Path) -> None:
    store = KnowledgeStore(tmp_path)
    first_source = source("version one")
    store.commit(first_source, (chunk(first_source),), pages={}, method_cards={})
    before = (tmp_path / "manifest.json").read_bytes()

    def fail_replace(source_path: Path, target_path: Path) -> None:
        del source_path, target_path
        raise OSError("simulated interruption")

    failing = KnowledgeStore(tmp_path, replacer=fail_replace)
    second_source = source("version two", source_id="source-v2")
    with pytest.raises(OSError, match="simulated interruption"):
        failing.commit(second_source, (chunk(second_source),), pages={}, method_cards={})

    assert (tmp_path / "manifest.json").read_bytes() == before
    assert not list(tmp_path.rglob("*.tmp"))


@pytest.mark.parametrize("name", ["../escape.md", "/absolute.md", r"folder\escape.md"])
def test_unsafe_output_paths_are_rejected(tmp_path: Path, name: str) -> None:
    item = source("version one")

    with pytest.raises(UnsafeKnowledgePathError):
        KnowledgeStore(tmp_path).commit(
            item,
            (chunk(item),),
            pages={name: "unsafe"},
            method_cards={},
        )


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="symbolic links unavailable")
def test_symbolic_link_escape_is_rejected(tmp_path: Path) -> None:
    outside = tmp_path.parent / f"outside-{datetime.now(tz=UTC).timestamp()}"
    outside.mkdir()
    item = source("version one")
    pages = tmp_path / "pages"
    pages.mkdir(parents=True)
    link = pages / "link"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symbolic link creation is not permitted")

    with pytest.raises(UnsafeKnowledgePathError):
        KnowledgeStore(tmp_path).commit(
            item,
            (chunk(item),),
            pages={"link/escape.md": "unsafe"},
            method_cards={},
        )
