"""Disposable SQLite projection of authoritative workflow events."""

import sqlite3

from llm_materials.workflow.events import WorkflowEvent
from llm_materials.workflow.states import ProjectState, WorkflowPhase, fold_events

from .layout import StorageLayout


class StateIndex:
    def __init__(self, layout: StorageLayout) -> None:
        self.layout = layout

    def _connect(self) -> sqlite3.Connection:
        self.layout.index_file.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.layout.index_file)
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS project_state (
                project_id TEXT PRIMARY KEY,
                revision INTEGER NOT NULL,
                phase TEXT NOT NULL,
                last_event_hash TEXT NOT NULL
            )
            """
        )
        return connection

    def rebuild(self, project_id: str, events: list[WorkflowEvent]) -> ProjectState:
        state = fold_events(events)
        if state.project_id != project_id:
            raise ValueError("project_id does not match event stream")
        connection = self._connect()
        try:
            with connection:
                connection.execute("DELETE FROM project_state WHERE project_id = ?", (project_id,))
                connection.execute(
                    """
                    INSERT INTO project_state(project_id, revision, phase, last_event_hash)
                    VALUES (?, ?, ?, ?)
                    """,
                    (state.project_id, state.revision, state.phase.value, state.last_event_hash),
                )
        finally:
            connection.close()
        return state

    def get(self, project_id: str) -> ProjectState | None:
        connection = self._connect()
        try:
            row = connection.execute(
                """
                SELECT project_id, revision, phase, last_event_hash
                FROM project_state WHERE project_id = ?
                """,
                (project_id,),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            return None
        return ProjectState(
            project_id=row[0],
            revision=row[1],
            phase=WorkflowPhase(row[2]),
            last_event_hash=row[3],
        )
