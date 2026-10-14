from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from pydantic import ValidationError
from scientific_reasoning.clients.pricing import PricingCatalog, PricingEntry


def write_catalog(path: Path, models: list[dict[str, object]]) -> None:
    path.write_text(json.dumps({"models": models}), encoding="utf-8")


def test_catalog_calculates_input_output_and_cached_token_cost(tmp_path: Path) -> None:
    path = tmp_path / "pricing.json"
    write_catalog(
        path,
        [
            {
                "model_id": "reasoner-1",
                "input_usd_per_million": 2.0,
                "output_usd_per_million": 8.0,
                "cached_input_usd_per_million": 0.5,
            }
        ],
    )

    catalog = PricingCatalog.from_json(path)

    assert catalog.cost("reasoner-1", 1_000_000, 500_000, 200_000) == pytest.approx(5.7)


def test_unknown_model_and_missing_catalog_return_unknown_cost(tmp_path: Path) -> None:
    catalog = PricingCatalog.from_json(tmp_path / "missing.json")

    assert catalog.cost("unknown", 10, 20, 0) is None


def test_missing_usage_returns_unknown_cost() -> None:
    catalog = PricingCatalog(
        models=(
            PricingEntry(
                model_id="reasoner-1",
                input_usd_per_million=2,
                output_usd_per_million=8,
            ),
        )
    )

    assert catalog.cost("reasoner-1", None, 20, 0) is None
    assert catalog.cost("reasoner-1", 10, None, 0) is None


@pytest.mark.parametrize("value", [-1, math.inf, -math.inf, math.nan])
def test_invalid_prices_are_rejected(value: float) -> None:
    with pytest.raises(ValidationError):
        PricingEntry(
            model_id="reasoner-1",
            input_usd_per_million=value,
            output_usd_per_million=1,
        )


def test_duplicate_models_are_rejected() -> None:
    entry = PricingEntry(
        model_id="reasoner-1",
        input_usd_per_million=1,
        output_usd_per_million=1,
    )

    with pytest.raises(ValidationError, match="duplicate model_id"):
        PricingCatalog(models=(entry, entry))
