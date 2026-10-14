from hashlib import sha256
from pathlib import Path

from scientific_reasoning.knowledge.chunking import KnowledgeChunker
from scientific_reasoning.knowledge.models import IngestState
from scientific_reasoning.knowledge.parsers import ParsedDocument, ParsedSection


def test_chunks_preserve_page_heading_location_overlap_and_links() -> None:
    text = "Tdamp controls thermostat damping. " * 8
    document = ParsedDocument(
        path=Path("manual.pdf"),
        state=IngestState.PARSED,
        sections=(
            ParsedSection(
                section_path=("LAMMPS", "fix npt"),
                page_number=42,
                text=text,
                character_start=500,
                character_end=500 + len(text),
            ),
        ),
    )

    chunks = KnowledgeChunker(max_characters=90, overlap_characters=15).chunk(
        "source-manual",
        document,
    )

    assert len(chunks) > 1
    assert all(chunk.page_number == 42 for chunk in chunks)
    assert all(chunk.section_path == ("LAMMPS", "fix npt") for chunk in chunks)
    assert all(len(chunk.text) <= 90 for chunk in chunks)
    assert all(chunk.text_hash == sha256(chunk.text.encode()).hexdigest() for chunk in chunks)
    for previous, current in zip(chunks, chunks[1:], strict=False):
        assert current.character_start < previous.character_end
        assert previous.character_end - current.character_start <= 15
        assert current.chunk_id in previous.forward_links
        assert previous.chunk_id in current.backlinks


def test_chunker_never_crosses_page_boundaries() -> None:
    document = ParsedDocument(
        path=Path("manual.pdf"),
        state=IngestState.PARSED,
        sections=(
            ParsedSection(
                section_path=("Manual",),
                page_number=1,
                text="A" * 80,
                character_start=0,
                character_end=80,
            ),
            ParsedSection(
                section_path=("Manual",),
                page_number=2,
                text="B" * 80,
                character_start=80,
                character_end=160,
            ),
        ),
    )

    chunks = KnowledgeChunker(max_characters=50, overlap_characters=5).chunk(
        "source-manual",
        document,
    )

    assert all(set(chunk.text) in ({"A"}, {"B"}) for chunk in chunks)
