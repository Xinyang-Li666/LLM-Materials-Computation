from llm_materials.workflow.approval import canonical_json, content_hash


def test_canonical_hash_is_key_order_independent() -> None:
    first = {"goal": "diffusion", "temperature_K": 1000}
    second = {"temperature_K": 1000, "goal": "diffusion"}

    assert canonical_json(first) == canonical_json(second)
    assert content_hash(first) == content_hash(second)


def test_substantive_change_changes_hash() -> None:
    original = {"temperature_K": 1000, "description": "initial wording"}
    changed = {"temperature_K": 1100, "description": "initial wording"}

    assert content_hash(original) != content_hash(changed)


def test_configured_descriptive_change_is_non_substantive() -> None:
    original = {"temperature_K": 1000, "description": "initial wording"}
    revised = {"temperature_K": 1000, "description": "clearer wording"}

    assert content_hash(original, ignored_fields={"description"}) == content_hash(
        revised, ignored_fields={"description"}
    )
