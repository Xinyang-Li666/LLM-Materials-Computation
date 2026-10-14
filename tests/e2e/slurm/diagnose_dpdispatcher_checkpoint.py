"""Diagnose DPDispatcher hash stability without printing configuration values."""

import argparse
import copy
import hashlib
import json
from pathlib import Path
from typing import Any

from dpdispatcher import Submission  # type: ignore[import-untyped]


def sha1_json(value: object) -> str:
    return hashlib.sha1(json.dumps(value).encode("utf-8"), usedforsecurity=False).hexdigest()


def static_payload(payload: dict[str, Any]) -> dict[str, Any]:
    value = copy.deepcopy(payload)
    for wrapped_job in value["belonging_jobs"]:
        job = next(iter(wrapped_job.values()))
        for field in ("job_state", "job_id", "fail_count"):
            job.pop(field, None)
    return value


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("checkpoint", type=Path)
    args = parser.parse_args()
    payload = json.loads(args.checkpoint.read_text(encoding="utf-8"))
    before = static_payload(payload)
    recovered = Submission.deserialize(payload)
    after = recovered.serialize(if_static=True)
    print(
        json.dumps(
            {
                "before_hash": sha1_json(before),
                "after_hash": sha1_json(after),
                "semantic_equal": before == after,
                "serialized_text_equal": json.dumps(before) == json.dumps(after),
                "top_level_order_equal": list(before) == list(after),
                "machine_order_equal": list(before["machine"]) == list(after["machine"]),
                "resources_order_equal": list(before["resources"])
                == list(after["resources"]),
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
