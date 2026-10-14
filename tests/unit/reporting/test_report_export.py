from pathlib import Path

from llm_materials.reporting.export import export_derivatives, write_markdown


def test_successful_derivatives_leave_markdown_as_canonical_source(tmp_path: Path) -> None:
    markdown_path = tmp_path / "report.md"
    write_markdown(markdown_path, "# Canonical report\n")

    result = export_derivatives(
        markdown_path,
        html_path=tmp_path / "report.html",
        pdf_path=tmp_path / "report.pdf",
        html_renderer=lambda text: f"<html>{text}</html>".encode(),
        pdf_renderer=lambda text: b"%PDF-1.7\n" + text.encode(),
    )

    assert result.failures == ()
    assert (tmp_path / "report.html").read_text() == "<html># Canonical report\n</html>"
    assert (tmp_path / "report.pdf").read_bytes().startswith(b"%PDF-1.7")
    assert markdown_path.read_text() == "# Canonical report\n"


def test_failed_derivative_does_not_modify_markdown_or_other_outputs(tmp_path: Path) -> None:
    markdown_path = tmp_path / "report.md"
    original = b"# Canonical report\n"
    markdown_path.write_bytes(original)

    def fail(_: str) -> bytes:
        raise RuntimeError("renderer unavailable")

    result = export_derivatives(
        markdown_path,
        html_path=tmp_path / "report.html",
        pdf_path=None,
        html_renderer=fail,
        pdf_renderer=None,
    )

    assert result.failures[0].format == "html"
    assert markdown_path.read_bytes() == original
    assert not (tmp_path / "report.html").exists()
