from __future__ import annotations

from pathlib import Path

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from scientific_reasoning.knowledge.models import IngestState
from scientific_reasoning.knowledge.parsers import (
    DocumentParseError,
    DocumentParserRegistry,
)

FIXTURES = Path(__file__).parents[2] / "fixtures" / "knowledge"


def write_pdf(path: Path, pages: list[str]) -> None:
    writer = PdfWriter()
    for text in pages:
        page = writer.add_blank_page(width=300, height=300)
        if not text:
            continue
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {
                NameObject("/Font"): DictionaryObject(
                    {NameObject("/F1"): writer._add_object(font)}
                )
            }
        )
        stream = DecodedStreamObject()
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream.set_data(f"BT /F1 12 Tf 72 200 Td ({escaped}) Tj ET".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    with path.open("wb") as handle:
        writer.write(handle)


def test_pdf_parser_preserves_page_numbers_and_text() -> None:
    result = DocumentParserRegistry().parse(FIXTURES / "sample.pdf")

    assert result.state is IngestState.PARSED
    assert [(section.page_number, section.text) for section in result.sections] == [
        (1, "NPT page one"),
        (2, "Tdamp page two"),
    ]


def test_markdown_and_html_preserve_heading_hierarchy() -> None:
    registry = DocumentParserRegistry()

    markdown = registry.parse(FIXTURES / "sample-manual.md")
    html = registry.parse(FIXTURES / "sample-book.html")

    assert markdown.sections[-1].section_path == (
        "LAMMPS Manual",
        "fix npt",
        "Damping",
    )
    assert html.sections[-1].section_path == ("Molecular Dynamics", "NPT ensemble")


def test_plain_text_is_one_located_section(tmp_path: Path) -> None:
    path = tmp_path / "notes.txt"
    path.write_text("A short scientific note.", encoding="utf-8")

    result = DocumentParserRegistry().parse(path)

    assert len(result.sections) == 1
    assert result.sections[0].section_path == ("notes",)


@pytest.mark.parametrize(
    ("name", "content", "code"),
    [
        ("false.pdf", b"plain text", "CONTENT_TYPE_MISMATCH"),
        ("broken.pdf", b"%PDF-not-valid", "DAMAGED_DOCUMENT"),
        ("empty.md", b"", "EMPTY_DOCUMENT"),
        ("false.html", b"plain text", "CONTENT_TYPE_MISMATCH"),
    ],
)
def test_invalid_or_mismatched_documents_have_diagnostic_errors(
    tmp_path: Path,
    name: str,
    content: bytes,
    code: str,
) -> None:
    path = tmp_path / name
    path.write_bytes(content)

    with pytest.raises(DocumentParseError) as caught:
        DocumentParserRegistry().parse(path)

    assert caught.value.code == code


def test_image_only_pdf_requires_ocr_without_empty_knowledge(tmp_path: Path) -> None:
    path = tmp_path / "scan.pdf"
    write_pdf(path, ["", ""])

    result = DocumentParserRegistry().parse(path)

    assert result.state is IngestState.OCR_REQUIRED
    assert result.sections == ()
