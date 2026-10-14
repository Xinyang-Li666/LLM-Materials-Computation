from pathlib import Path

from llm_materials.reporting.release_audit import (
    audit_release_tree,
    audit_tracked_release_tree,
)

PROJECT_ROOT = Path(__file__).parents[3]


def test_current_public_tree_contains_no_restricted_research_assets() -> None:
    report = audit_tracked_release_tree(PROJECT_ROOT)

    assert report.passed, report.violations
    assert report.scanned_files > 0


def test_user_knowledge_papers_models_credentials_and_rating_data_are_blocked(
    tmp_path: Path,
) -> None:
    files = {
        "wiki/private-note.md": "user knowledge",
        "raw/papers/article.pdf": "%PDF private paper",
        "models/private.pb": "binary model",
        "credentials/id_rsa": (
            "-----BEGIN OPENSSH PRIVATE KEY-----\n"
            "cHJpdmF0ZS1rZXktbWF0ZXJpYWw=\n"
            "-----END OPENSSH PRIVATE KEY-----\n"
        ),
        "journal-ratings.xlsx": "unlicensed community table",
        "database/private-results.json": "private research data",
        "books/chapter.txt": "private book full text",
        "parsed-cache/document.json": "private parsed full-text cache",
        "private-method-cards/project-card.md": "private method card",
    }
    for relative, content in files.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    report = audit_release_tree(tmp_path)

    assert report.passed is False
    assert {item.code for item in report.violations} == {
        "CREDENTIAL_MATERIAL",
        "DP_MODEL_BINARY",
        "FULL_TEXT_DOCUMENT",
        "PRIVATE_RESEARCH_DATA",
        "UNLICENSED_RATING_DATA",
        "USER_KNOWLEDGE_PATH",
        "PARSED_KNOWLEDGE_CACHE",
        "PRIVATE_METHOD_CARD",
    }


def test_build_and_git_metadata_are_ignored_but_source_files_are_counted(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "private-key.pem").write_text("ignored", encoding="utf-8")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "article.pdf").write_text("ignored", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "module.py").write_text("VALUE = 1\n", encoding="utf-8")

    report = audit_release_tree(tmp_path)

    assert report.passed is True
    assert report.scanned_files == 1


def test_release_audit_rejects_local_configuration_and_json_secrets(
    tmp_path: Path,
) -> None:
    local = tmp_path / ".local"
    local.mkdir()
    (local / "config.json").write_text('{"api_key":"CANARY"}', encoding="utf-8")
    (tmp_path / "export.json").write_text(
        '{"private_key_path":"D:/private/id_rsa"}', encoding="utf-8"
    )

    report = audit_release_tree(tmp_path)

    assert report.passed is False
    assert {item.code for item in report.violations} == {
        "LOCAL_CONFIGURATION",
        "CREDENTIAL_MATERIAL",
    }
