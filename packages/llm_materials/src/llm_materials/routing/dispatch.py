"""Create bounded requests for the Codex collaboration surface."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Callable
from pathlib import Path, PurePosixPath

from pydantic import field_validator

from ..config.models import ReasoningEffort
from ..contracts.common import NonEmptyStr, StrictContract
from .codex_policy import CodexModelPolicy, ModelTier, ScientificRole


class ScientificTaskSpec(StrictContract):
    task_id: NonEmptyStr
    role: ScientificRole
    prompt: NonEmptyStr
    allowed_paths: tuple[NonEmptyStr, ...] = ()
    read_only: bool = True
    expected_contract: NonEmptyStr
    parent_artifact_refs: tuple[NonEmptyStr, ...] = ()
    dependencies: tuple[NonEmptyStr, ...] = ()

    @field_validator("allowed_paths")
    @classmethod
    def paths_are_publicly_safe(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        for value in values:
            path = PurePosixPath(value.replace("\\", "/"))
            if path.is_absolute() or ".." in path.parts or ".local" in path.parts:
                raise ValueError("allowed path must be relative and non-private")
        return values


class CodexDispatchRequest(StrictContract):
    dispatch_id: NonEmptyStr
    task_id: NonEmptyStr
    role: ScientificRole
    model: NonEmptyStr
    reasoning_effort: ReasoningEffort
    bounded_prompt: NonEmptyStr
    allowed_paths: tuple[NonEmptyStr, ...]
    read_only: bool
    expected_contract: NonEmptyStr
    parent_artifact_refs: tuple[NonEmptyStr, ...]
    cannot_approve_or_submit: bool = True


class DispatchPlan(StrictContract):
    root_task_ids: tuple[NonEmptyStr, ...]
    batches: tuple[tuple[CodexDispatchRequest, ...], ...]
    pending_approval_task_ids: tuple[NonEmptyStr, ...] = ()


class DispatchPlanningError(ValueError):
    pass


def plan_codex_dispatch(
    tasks: tuple[ScientificTaskSpec, ...],
    policy: CodexModelPolicy,
    *,
    root_context: tuple[str, ...],
) -> DispatchPlan:
    context = "\n".join(root_context)
    if len(context) > 3000:
        raise DispatchPlanningError("CONTEXT_BUDGET_EXCEEDED")
    if re.search(r"(?i)(api[_-]?key|private[_-]?key|BEGIN .* PRIVATE KEY|config\.json)", context):
        raise DispatchPlanningError("PRIVATE_CONTEXT_FORBIDDEN")
    root_ids: list[str] = []
    pending: list[str] = []
    requests: list[tuple[CodexDispatchRequest, bool]] = []
    routine_count = sum(
        policy.resolve(item.role).tier is ModelTier.ROUTINE for item in tasks
    )
    for item in tasks:
        route = policy.resolve(item.role)
        if route.approval_required or route.actual_model is None or route.actual_effort is None:
            pending.append(item.task_id)
            continue
        if route.tier is ModelTier.ROOT or (
            route.tier is ModelTier.ROUTINE and routine_count == 1
        ):
            root_ids.append(item.task_id)
            continue
        prompt = item.prompt + (f"\n\nSelected context:\n{context}" if context else "")
        if len(prompt) > 4000:
            raise DispatchPlanningError("PROMPT_BUDGET_EXCEEDED")
        request = CodexDispatchRequest(
            dispatch_id=_dispatch_id(item, route.actual_model, route.actual_effort.value),
            task_id=item.task_id,
            role=item.role,
            model=route.actual_model,
            reasoning_effort=route.actual_effort,
            bounded_prompt=prompt,
            allowed_paths=item.allowed_paths,
            read_only=item.read_only,
            expected_contract=item.expected_contract,
            parent_artifact_refs=item.parent_artifact_refs,
        )
        parallel_safe = item.read_only and not item.dependencies
        requests.append((request, parallel_safe))
    batches: list[tuple[CodexDispatchRequest, ...]] = []
    parallel: list[CodexDispatchRequest] = []
    cap = policy.config.max_parallel_workers
    for request, safe in requests:
        if not safe:
            if parallel:
                batches.extend(_chunks(parallel, cap))
                parallel = []
            batches.append((request,))
        else:
            parallel.append(request)
    if parallel:
        batches.extend(_chunks(parallel, cap))
    return DispatchPlan(
        root_task_ids=tuple(root_ids),
        batches=tuple(batches),
        pending_approval_task_ids=tuple(pending),
    )


def _chunks(
    requests: list[CodexDispatchRequest], cap: int
) -> list[tuple[CodexDispatchRequest, ...]]:
    return [tuple(requests[index : index + cap]) for index in range(0, len(requests), cap)]


class CodexDispatchResult(StrictContract):
    dispatch_id: NonEmptyStr
    task_id: NonEmptyStr
    actual_model: NonEmptyStr
    actual_effort: ReasoningEffort
    expected_contract: NonEmptyStr
    output: dict[str, object]


class DispatchLedger:
    """Idempotent intent/result persistence around the external Codex spawn surface."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def record_plan(self, project_id: str, plan: DispatchPlan) -> None:
        for batch in plan.batches:
            for request in batch:
                path = self._path(project_id, request.dispatch_id)
                payload = {"status": "pending", "request": request.model_dump(mode="json")}
                if path.exists():
                    existing = json.loads(path.read_text(encoding="utf-8"))
                    if existing.get("request") != payload["request"]:
                        raise DispatchPlanningError("DISPATCH_ID_CONFLICT")
                    continue
                _atomic_json(path, payload)

    def pending(self, project_id: str) -> tuple[CodexDispatchRequest, ...]:
        directory = self.root / project_id / "routing" / "dispatches"
        if not directory.is_dir():
            return ()
        requests: list[CodexDispatchRequest] = []
        for path in sorted(directory.glob("*.json")):
            payload = json.loads(path.read_text(encoding="utf-8"))
            if payload.get("status") == "pending":
                requests.append(CodexDispatchRequest.model_validate(payload["request"]))
        return tuple(requests)

    def complete(
        self,
        project_id: str,
        result: CodexDispatchResult,
        *,
        validator: Callable[[dict[str, object]], bool],
    ) -> None:
        path = self._path(project_id, result.dispatch_id)
        if not path.is_file():
            raise DispatchPlanningError("DISPATCH_INTENT_MISSING")
        payload = json.loads(path.read_text(encoding="utf-8"))
        request = CodexDispatchRequest.model_validate(payload["request"])
        if (
            request.task_id != result.task_id
            or request.expected_contract != result.expected_contract
            or not validator(result.output)
        ):
            raise DispatchPlanningError("DISPATCH_RESULT_INVALID")
        if payload.get("status") == "completed":
            if payload.get("result") != result.model_dump(mode="json"):
                raise DispatchPlanningError("DISPATCH_RESULT_CONFLICT")
            return
        payload.update(status="completed", result=result.model_dump(mode="json"))
        _atomic_json(path, payload)

    def _path(self, project_id: str, dispatch_id: str) -> Path:
        if re.fullmatch(r"[A-Za-z0-9._-]+", project_id) is None:
            raise DispatchPlanningError("INVALID_PROJECT_ID")
        return self.root / project_id / "routing" / "dispatches" / f"{dispatch_id}.json"


def _dispatch_id(task: ScientificTaskSpec, model: str, effort: str) -> str:
    payload = {
        "task_id": task.task_id,
        "role": task.role.value,
        "prompt": task.prompt,
        "model": model,
        "effort": effort,
        "contract": task.expected_contract,
        "parents": task.parent_artifact_refs,
    }
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return f"dispatch-{hashlib.sha256(canonical.encode()).hexdigest()[:24]}"


def _atomic_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as stream:
        temporary = Path(stream.name)
        json.dump(payload, stream, ensure_ascii=False, sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
