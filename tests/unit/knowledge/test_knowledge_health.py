from pathlib import Path

from scientific_reasoning.knowledge.health import inspect_knowledge_health


def test_health_reports_structural_and_content_diagnostics(tmp_path: Path) -> None:
    (tmp_path / "methods").mkdir()
    (tmp_path / "literature").mkdir()
    (tmp_path / "concepts").mkdir()
    (tmp_path / "methods" / "long.md").write_text(
        "# Long method\n[[missing-page]]\n" + "x" * 500,
        encoding="utf-8",
    )
    (tmp_path / "literature" / "paper.md").write_text(
        "# Paper without DOI\nResult.", encoding="utf-8"
    )
    duplicate = "# Duplicate\nSame body"
    (tmp_path / "concepts" / "one.md").write_text(duplicate, encoding="utf-8")
    (tmp_path / "concepts" / "two.md").write_text(duplicate, encoding="utf-8")
    (tmp_path / "concepts" / "orphan.md").write_text("# Orphan", encoding="utf-8")
    (tmp_path / "manifest.json").write_text("{broken", encoding="utf-8")

    result = inspect_knowledge_health(tmp_path, max_method_characters=200)

    assert result.metrics["broken_links"] >= 1
    assert result.metrics["orphan_pages"] >= 1
    assert result.metrics["corrupt_indexes"] == 1
    assert result.metrics["missing_doi"] == 1
    assert result.metrics["overlong_method_pages"] == 1
    assert result.metrics["duplicate_pages"] >= 1
    assert not result.modified_paths
