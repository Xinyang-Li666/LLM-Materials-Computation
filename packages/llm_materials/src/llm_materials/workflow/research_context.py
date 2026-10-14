"""Versioned, human-readable research progress stored with project artifacts."""

from __future__ import annotations

from typing import Literal

from llm_materials.config.models import ResearchCollaborationMode
from llm_materials.contracts.common import NonEmptyStr, StrictContract
from llm_materials.storage.layout import StorageLayout
from llm_materials.workflow.artifacts import (
    ResearchArtifact,
    ResearchArtifactStore,
    ResearchArtifactType,
)


class ResearchContext(StrictContract):
    objective: NonEmptyStr
    collaboration_mode: ResearchCollaborationMode | None = None
    progress_markdown: NonEmptyStr
    report_refs: tuple[NonEmptyStr, ...] = ()


class ResearchContextUpdate(StrictContract):
    artifact: ResearchArtifact
    mirror_status: Literal["updated", "preserved_user_file", "failed"]


class ResearchContextService:
    def __init__(
        self, layout: StorageLayout, artifacts: ResearchArtifactStore | None = None
    ) -> None:
        self._layout = layout
        self._artifacts = artifacts or ResearchArtifactStore(layout)

    def read(self, project_id: str, version: int | None = None) -> ResearchArtifact | None:
        self._layout.project_dir(project_id)
        if version is not None and version < 1:
            raise ValueError("version must be positive")
        selected = (
            version
            if version is not None
            else self._artifacts.next_version(
                project_id, ResearchArtifactType.RESEARCH_CONTEXT
            )
            - 1
        )
        if selected == 0:
            return None
        artifact = self._artifacts.read(
            project_id, ResearchArtifactType.RESEARCH_CONTEXT, selected
        )
        if artifact is not None:
            ResearchContext.model_validate(artifact.content)
        return artifact

    def update(
        self, project_id: str, context: ResearchContext, *, expected_version: int
    ) -> ResearchContextUpdate:
        if expected_version < 0:
            raise ValueError("expected_version must be nonnegative")
        current = self.read(project_id)
        current_version = current.version if current is not None else 0
        if expected_version != current_version:
            raise ValueError("stale research context version")
        if current is not None and "collaboration_mode" not in context.model_fields_set:
            previous = ResearchContext.model_validate(current.content)
            context = context.model_copy(
                update={"collaboration_mode": previous.collaboration_mode}
            )
        content = context.model_dump(mode="json")
        if current is not None and current.content == content:
            return ResearchContextUpdate(
                artifact=current, mirror_status=self._write_mirror(current)
            )
        artifact = self._artifacts.write(
            project_id,
            ResearchArtifactType.RESEARCH_CONTEXT,
            current_version + 1,
            content,
        )
        return ResearchContextUpdate(
            artifact=artifact, mirror_status=self._write_mirror(artifact)
        )

    def _write_mirror(
        self, artifact: ResearchArtifact
    ) -> Literal["updated", "preserved_user_file", "failed"]:
        project_dir = artifact.path.parents[2]
        mirror = project_dir / "research-progress.md"
        marker = f"<!-- llm-materials-research-context-version: {artifact.version} -->"
        if mirror.exists():
            try:
                existing = mirror.read_text(encoding="utf-8")
            except OSError:
                return "failed"
            if "<!-- llm-materials-research-context-version:" not in existing:
                return "preserved_user_file"
        context = ResearchContext.model_validate(artifact.content)
        text = (
            f"# 研究进展：{context.objective}\n\n{marker}\n\n"
            f"协作模式：`{context.collaboration_mode.value if context.collaboration_mode else '继承默认配置'}`\n\n"
            f"{context.progress_markdown.strip()}\n"
        )
        if context.report_refs:
            text += "\n## 阶段报告\n\n" + "\n".join(f"- [{ref}]({ref})" for ref in context.report_refs) + "\n"
        temporary = mirror.with_name(f".{mirror.name}.v{artifact.version}.tmp")
        try:
            temporary.write_text(text, encoding="utf-8", newline="\n")
            temporary.replace(mirror)
        except OSError:
            return "failed"
        finally:
            temporary.unlink(missing_ok=True)
        return "updated"
