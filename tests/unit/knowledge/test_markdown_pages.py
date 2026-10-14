from __future__ import annotations

import os
from pathlib import Path

import pytest
from scientific_reasoning.knowledge.markdown import (
    DuplicateDocumentIdError,
    MarkdownLoadError,
    discover_markdown,
    load_markdown,
    render_markdown,
)


@pytest.mark.parametrize("suffix", [".md", ".markdown"])
def test_plain_markdown_gets_stable_legacy_identity_and_roundtrips(
    tmp_path: Path, suffix: str
) -> None:
    path = tmp_path / f"中文手册{suffix}"
    body = (
        "# NPT 方法\n\n| 参数 | 含义 |\n|---|---|\n| Tdamp | 阻尼 |\n\n"
        "```lammps\nfix 1 all npt\n```\n\n[[弹性常数]]\n"
    )
    path.write_text(body, encoding="utf-8")

    page = load_markdown(path, root=tmp_path, root_id="legacy-wiki")
    rendered = render_markdown(page)
    copied = tmp_path / f"copy{suffix}"
    copied.write_text(rendered, encoding="utf-8")
    reloaded = load_markdown(copied, root=tmp_path, root_id="legacy-wiki")

    assert page.document_id.startswith("legacy-")
    assert page.body == body
    assert reloaded.document_id == page.document_id
    assert reloaded.body == body
    assert "[[弹性常数]]" in rendered
    assert page.metadata["title"] == "NPT 方法"


def test_existing_frontmatter_preserves_unknown_fields(tmp_path: Path) -> None:
    path = tmp_path / "method.md"
    path.write_text(
        "---\ndocument_id: method-npt\ntitle: NPT\ncustom:\n  owner: 用户\n"
        "tags: [LAMMPS, NPT]\n---\n# 正文\n",
        encoding="utf-8",
    )

    page = load_markdown(path, root=tmp_path)
    reloaded_path = tmp_path / "rendered.md"
    reloaded_path.write_text(render_markdown(page), encoding="utf-8")
    reloaded = load_markdown(reloaded_path, root=tmp_path)

    assert reloaded.document_id == "method-npt"
    assert reloaded.metadata["custom"] == {"owner": "用户"}
    assert reloaded.metadata["tags"] == ["LAMMPS", "NPT"]


@pytest.mark.parametrize(
    ("name", "content", "message"),
    [
        ("empty.md", "", "empty"),
        ("broken.md", "---\nkey: [broken\n---\nbody", "frontmatter"),
        ("wrong.txt", "body", "extension"),
    ],
)
def test_invalid_markdown_reports_the_source_path(
    tmp_path: Path, name: str, content: str, message: str
) -> None:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")

    with pytest.raises(MarkdownLoadError, match=message) as captured:
        load_markdown(path, root=tmp_path)

    assert str(path) in str(captured.value)


def test_duplicate_explicit_document_id_is_rejected(tmp_path: Path) -> None:
    for name in ("one.md", "two.md"):
        (tmp_path / name).write_text(
            "---\ndocument_id: duplicate\n---\n# Body\n", encoding="utf-8"
        )

    with pytest.raises(DuplicateDocumentIdError, match="duplicate"):
        discover_markdown(tmp_path)


def test_path_outside_root_is_rejected(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_text("# Outside\n", encoding="utf-8")

    with pytest.raises(MarkdownLoadError, match="outside root"):
        load_markdown(outside, root=root)


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="symbolic links unavailable")
def test_symlink_outside_root_is_rejected(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_text("# Outside\n", encoding="utf-8")
    link = root / "link.md"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symbolic link creation is not permitted")

    with pytest.raises(MarkdownLoadError, match="outside root"):
        load_markdown(link, root=root)
