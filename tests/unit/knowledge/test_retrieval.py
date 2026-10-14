from hashlib import sha256

from scientific_reasoning.knowledge.models import KnowledgeChunk
from scientific_reasoning.knowledge.retrieval import KnowledgeRetriever, RetrievalStopReason


def chunk(
    chunk_id: str,
    text: str,
    section_path: tuple[str, ...],
    *,
    page_number: int | None = None,
    backlinks: tuple[str, ...] = (),
    forward_links: tuple[str, ...] = (),
) -> KnowledgeChunk:
    return KnowledgeChunk(
        chunk_id=chunk_id,
        source_id="manual",
        page_number=page_number,
        section_path=section_path,
        text=text,
        text_hash=sha256(text.encode()).hexdigest(),
        character_start=0,
        character_end=len(text),
        backlinks=backlinks,
        forward_links=forward_links,
    )


def test_heading_matches_rank_above_body_and_order_is_stable() -> None:
    chunks = (
        chunk("body", "The fix npt command appears in body.", ("Other",)),
        chunk("section", "Details.", ("LAMMPS", "fix npt")),
        chunk("title", "Details.", ("fix npt", "Syntax")),
    )
    retriever = KnowledgeRetriever(chunks)

    first = retriever.search(
        "fix npt",
        topic_paths=(),
        top_k=3,
        max_chunks=3,
        max_characters=500,
        follow_links=False,
    )
    second = retriever.search(
        "fix npt",
        topic_paths=(),
        top_k=3,
        max_chunks=3,
        max_characters=500,
        follow_links=False,
    )

    assert [hit.chunk.chunk_id for hit in first.hits] == ["title", "section", "body"]
    assert first == second


def test_chinese_terms_and_lammps_command_phrases_are_searchable() -> None:
    retriever = KnowledgeRetriever(
        (
            chunk("cn", "恒温恒压系综用于平衡结构。", ("分子动力学",)),
            chunk("cmd", "Syntax and damping parameters.", ("LAMMPS", "fix npt")),
        )
    )

    assert retriever.search(
        "恒温恒压",
        topic_paths=(),
        top_k=1,
        max_chunks=1,
        max_characters=100,
    ).hits[0].chunk.chunk_id == "cn"
    assert retriever.search(
        "fix npt",
        topic_paths=(),
        top_k=1,
        max_chunks=1,
        max_characters=100,
    ).hits[0].chunk.chunk_id == "cmd"


def test_all_budgets_apply_and_links_expand_only_one_round() -> None:
    chunks = (
        chunk("a", "Tdamp primary", ("LAMMPS",), forward_links=("b",)),
        chunk("b", "neighbor", ("LAMMPS",), backlinks=("a",), forward_links=("c",)),
        chunk("c", "second neighbor", ("LAMMPS",), backlinks=("b",)),
        chunk("d", "Tdamp duplicate", ("Other",)),
    )
    result = KnowledgeRetriever(chunks).search(
        "Tdamp",
        topic_paths=("LAMMPS",),
        top_k=1,
        max_chunks=3,
        max_characters=40,
        follow_links=True,
    )

    assert [hit.chunk.chunk_id for hit in result.hits] == ["a", "b"]
    assert result.trace.candidate_count == 3
    assert result.trace.selected_count == 2
    assert result.trace.selected_characters <= 40
    assert result.trace.stop_reason in {
        RetrievalStopReason.TOP_K,
        RetrievalStopReason.CHARACTER_BUDGET,
    }


def test_lammps_query_returns_relevant_fragments_not_whole_manual() -> None:
    chunks = tuple(
        chunk(
            f"chunk-{index}",
            "LAMMPS NPT Tdamp guidance" if index == 7 else f"Unrelated command {index} " * 20,
            ("LAMMPS", f"Chapter {index}"),
        )
        for index in range(30)
    )

    result = KnowledgeRetriever(chunks).search(
        "LAMMPS NPT Tdamp",
        topic_paths=("LAMMPS",),
        top_k=5,
        max_chunks=3,
        max_characters=120,
    )

    assert [hit.chunk.chunk_id for hit in result.hits] == ["chunk-7"]
    assert result.trace.selected_characters < sum(len(item.text) for item in chunks)


def test_exact_command_phrase_outranks_a_variant_heading() -> None:
    retriever = KnowledgeRetriever(
        (
            chunk(
                "variant",
                "Rigid-body thermostat and barostat syntax.",
                ("fix rigid/npt command",),
            ),
            chunk(
                "standard",
                "2.128 fix npt command. Syntax and damping parameters.",
                ("LAMMPS manual",),
            ),
        )
    )

    result = retriever.search(
        "fix npt command",
        topic_paths=(),
        top_k=2,
        max_chunks=2,
        max_characters=500,
        follow_links=False,
    )

    assert [hit.chunk.chunk_id for hit in result.hits] == ["standard", "variant"]


def test_rare_parameter_outweighs_many_common_query_terms() -> None:
    common = tuple(
        chunk(
            f"common-{index:02d}",
            "fix command syntax",
            ("Manual",),
        )
        for index in range(20)
    )
    retriever = KnowledgeRetriever(
        (*common, chunk("rare", "Pdamp pressure damping", ("Manual",)))
    )

    result = retriever.search(
        "fix command syntax Pdamp",
        topic_paths=(),
        top_k=1,
        max_chunks=1,
        max_characters=100,
        follow_links=False,
    )

    assert result.hits[0].chunk.chunk_id == "rare"


def test_page_context_adds_same_and_adjacent_page_but_not_a_second_hop() -> None:
    retriever = KnowledgeRetriever(
        (
            chunk(
                "main",
                "barostat_primary_7z",
                ("LAMMPS",),
                page_number=10,
            ),
            chunk(
                "same-page",
                "Tdamp controls temperature relaxation.",
                ("LAMMPS",),
                page_number=10,
            ),
            chunk(
                "next-page",
                "Do not add another time integrator to the same atoms.",
                ("LAMMPS",),
                page_number=11,
            ),
            chunk(
                "second-hop",
                "This page is outside one-round context.",
                ("LAMMPS",),
                page_number=12,
            ),
        )
    )

    result = retriever.search(
        "barostat_primary_7z",
        topic_paths=(),
        top_k=3,
        max_chunks=3,
        max_characters=500,
        follow_links=True,
    )

    assert [hit.chunk.chunk_id for hit in result.hits] == [
        "main",
        "same-page",
        "next-page",
    ]
    assert result.hits[1].matched_fields == ("page_context",)
    assert result.hits[2].matched_fields == ("page_context",)


def test_page_context_obeys_character_budget_and_no_match_stays_empty() -> None:
    retriever = KnowledgeRetriever(
        (
            chunk("main", "unique_primary", ("Manual",), page_number=3),
            chunk("context", "x" * 100, ("Manual",), page_number=4),
        )
    )

    limited = retriever.search(
        "unique_primary",
        topic_paths=(),
        top_k=2,
        max_chunks=2,
        max_characters=20,
    )
    missing = retriever.search(
        "definitely_absent_91f4",
        topic_paths=(),
        top_k=2,
        max_chunks=2,
        max_characters=200,
    )

    assert [hit.chunk.chunk_id for hit in limited.hits] == ["main"]
    assert limited.trace.stop_reason is RetrievalStopReason.CHARACTER_BUDGET
    assert missing.hits == ()
    assert missing.trace.stop_reason is RetrievalStopReason.NO_MATCH
