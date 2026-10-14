from __future__ import annotations

import re
import tomllib
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
UPSTREAM = (
    PROJECT_ROOT
    / "packages"
    / "scientific_reasoning"
    / "src"
    / "scientific_reasoning"
    / "knowledge"
    / "UPSTREAM.toml"
)


def test_scicrucible_source_manifest_is_complete_and_pinned() -> None:
    payload = tomllib.loads(UPSTREAM.read_text(encoding="utf-8"))

    assert payload["source"]["repository_path"] == r"D:\科研\SciCrucible"
    assert re.fullmatch(r"[0-9a-f]{40}", payload["source"]["commit"])
    assert payload["source"]["authorization_date"] == "2026-09-17"
    assert set(payload["source"]["capabilities"]) == {
        "forge-ingest",
        "forge-search",
        "forge-think",
        "forge-health",
    }

    files = payload["files"]
    assert len(files) == 4
    for item in files:
        assert re.fullmatch(r"[0-9a-f]{64}", item["sha256"])


def test_scicrucible_manifest_excludes_private_and_data_assets() -> None:
    payload = tomllib.loads(UPSTREAM.read_text(encoding="utf-8"))
    forbidden = {
        "wiki",
        "raw",
        "brainstorming",
        "database",
        "databases",
        "paper",
        "papers",
        "journal-ratings",
    }

    for item in payload["files"]:
        parts = set(Path(item["relative_path"]).parts)
        assert not (parts & forbidden)
