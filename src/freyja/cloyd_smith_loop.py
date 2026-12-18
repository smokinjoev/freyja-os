from __future__ import annotations

import json
import sqlite3
import subprocess
import uuid
import hashlib
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from freyja.config import settings


class CloydSmithJobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    UNKNOWN = "unknown"
    WAITING_FOR_INPUT = "waiting_for_input"
    VERIFYING = "verifying"
    VERIFIED = "verified"
    NEEDS_ATTENTION = "needs_attention"
    NEEDS_REVIEW = "needs_review"
    BLOCKED = "blocked"
    DONE = "done"
    STOPPING = "stopping"
    STOPPED = "stopped"
    STALE = "stale"


class CloydSmithJobCreate(BaseModel):
    model_config = ConfigDict(frozen=True)

    objective: str = Field(min_length=1)
    smith_alias: str = "freyja-code"
    scope: str = ""
    acceptance_criteria: list[str] = Field(default_factory=list)
    check_commands: list[str] = Field(default_factory=list)
    current_prompt: str = Field(min_length=1)
    created_by: str = "joe"
    metadata: dict[str, Any] = Field(default_factory=dict)


class CloydSmithJobUpdate(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: CloydSmithJobStatus | None = None
    iteration: int | None = Field(default=None, ge=0)
    phase: str | None = None
    check_commands: list[str] | None = None
    current_prompt: str | None = None
    next_action: str | None = None
    session_id: str | None = None
    submission_id: str | None = None
    stop_intent: str | None = None
    last_evidence: dict[str, Any] | None = None
    revision_evidence: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None
    error: str | None = None


class CloydSmithJob(BaseModel):
    job_id: str
    objective: str
    smith_alias: str
    scope: str
    acceptance_criteria: list[str]
    check_commands: list[str]
    current_prompt: str
    status: CloydSmithJobStatus
    iteration: int = 0
    phase: str
    created_by: str
    metadata: dict[str, Any]
    next_action: str | None = None
    session_id: str | None = None
    submission_id: str | None = None
    stop_intent: str | None = None
    last_evidence: dict[str, Any] | None = None
    revision_evidence: dict[str, Any] | None = None
    error: str | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class AgentRunHeartbeat(BaseModel):
    model_config = ConfigDict(frozen=True)

    job_id: str
    agent: str
    alias: str
    session_id: str | None = None
    state: str
    phase: str
    last_action: str
    last_message: str = ""
    last_error: str = ""
    working_directory: str = ""
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    started_at: datetime | None = None
    last_activity_at: datetime | None = None
    last_verified_progress_at: datetime | None = None
    stale_after_seconds: int = Field(default=300, ge=1)
    stop_reason: str | None = None


def job_archive_info(job: CloydSmithJob) -> dict[str, Any]:
    metadata = job.metadata if isinstance(job.metadata, dict) else {}
    archive = metadata.get("agent_runs_archive")
    if isinstance(archive, dict):
        return archive
    if metadata.get("archived") is True:
        return {"archived": True}
    return {}


def job_is_archived(job: CloydSmithJob) -> bool:
    return job_archive_info(job).get("archived") is True


def default_cloyd_smith_database_path() -> Path:
    configured = getattr(settings, "cloyd_smith_loop_database_path", "")
    if configured:
        return Path(configured).expanduser()
    return Path(settings.freyja3_worker_database_path).expanduser().with_name("cloyd_smith_loop.db")


def default_cloyd_smith_supervisor_heartbeat_path(database_path: str | Path | None = None) -> Path:
    if database_path is None:
        database_path = default_cloyd_smith_database_path()
    path = Path(database_path).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    return path.with_suffix(path.suffix + ".supervisor.json")


def read_supervisor_heartbeat(
    database_path: str | Path | None = None,
    *,
    now: datetime | None = None,
    stale_after_seconds: int = 90,
) -> dict[str, Any]:
    path = default_cloyd_smith_supervisor_heartbeat_path(database_path)
    if not path.exists():
        return {
            "ok": False,
            "status": "missing",
            "path": str(path),
            "age_seconds": None,
            "stale_after_seconds": stale_after_seconds,
            "error": "Supervisor heartbeat has not been written yet.",
        }
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "ok": False,
            "status": "unreadable",
            "path": str(path),
            "age_seconds": None,
            "stale_after_seconds": stale_after_seconds,
            "error": str(exc),
        }
    checked_at = now or datetime.now(UTC)
    updated_at_text = str(payload.get("updated_at") or "")
    try:
        updated_at = _dt(updated_at_text)
    except ValueError:
        return {
            "ok": False,
            "status": "invalid",
            "path": str(path),
            "age_seconds": None,
            "stale_after_seconds": stale_after_seconds,
            "error": f"Invalid supervisor heartbeat timestamp: {updated_at_text}",
            "payload": payload,
        }
    age_seconds = max(0, int((checked_at - updated_at).total_seconds()))
    stale = age_seconds > stale_after_seconds
    return {
        "ok": not stale and bool(payload.get("ok", True)),
        "status": "stale" if stale else str(payload.get("status") or "ok"),
        "path": str(path),
        "age_seconds": age_seconds,
        "stale_after_seconds": stale_after_seconds,
        "payload": payload,
    }


class CloydSmithJobStore:
    """Durable Freyja 5.2 ledger for the Cloyd supervisor and Smith worker loop."""

    def __init__(self, database_path: str | Path | None = None) -> None:
        self.database_path = Path(database_path or default_cloyd_smith_database_path()).expanduser()
        if not self.database_path.is_absolute():
            self.database_path = Path.cwd() / self.database_path
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_schema()

    def create(self, request: CloydSmithJobCreate) -> CloydSmithJob:
        now = datetime.now(UTC)
        job = CloydSmithJob(
            job_id=f"freyja52-{uuid.uuid4().hex[:12]}",
            objective=request.objective,
            smith_alias=request.smith_alias,
            scope=request.scope,
            acceptance_criteria=request.acceptance_criteria,
            check_commands=request.check_commands,
            current_prompt=request.current_prompt,
            status=CloydSmithJobStatus.QUEUED,
            phase="queued",
            created_by=request.created_by,
            metadata=request.metadata,
            next_action="send_to_smith",
            created_at=now,
            updated_at=now,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO cloyd_smith_jobs (
                    job_id, objective, smith_alias, scope,
                    acceptance_criteria_json, check_commands_json,
                    current_prompt, status, iteration, phase, created_by, metadata_json,
                    next_action, session_id, submission_id, stop_intent,
                    last_evidence_json, revision_evidence_json, error,
                    created_at, updated_at, completed_at
                )
                VALUES (?, ?, ?, ?, json(?), json(?), ?, ?, ?, ?, ?, json(?), ?, ?, ?, ?, json(?), json(?), ?, ?, ?, ?)
                """,
                _row_values(job),
            )
        return job

    def get(self, job_id: str) -> CloydSmithJob:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM cloyd_smith_jobs WHERE job_id = ?", (job_id,)).fetchone()
        if row is None:
            raise KeyError(job_id)
        return _job_from_row(row)

    def list_active(self, *, limit: int = 50, include_archived: bool = False) -> list[CloydSmithJob]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM cloyd_smith_jobs
                WHERE status IN (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ORDER BY created_at ASC, job_id ASC
                LIMIT ?
                """,
                (
                    CloydSmithJobStatus.QUEUED.value,
                    CloydSmithJobStatus.RUNNING.value,
                    CloydSmithJobStatus.UNKNOWN.value,
                    CloydSmithJobStatus.WAITING_FOR_INPUT.value,
                    CloydSmithJobStatus.VERIFYING.value,
                    CloydSmithJobStatus.NEEDS_ATTENTION.value,
                    CloydSmithJobStatus.NEEDS_REVIEW.value,
                    CloydSmithJobStatus.STOPPING.value,
                    CloydSmithJobStatus.STALE.value,
                    max(1, min(limit, 500)),
                ),
            ).fetchall()
        jobs = [_job_from_row(row) for row in rows]
        if not include_archived:
            jobs = [job for job in jobs if not job_is_archived(job)]
        return jobs[: max(1, min(limit, 500))]

    def list_recent_terminal(self, *, limit: int = 10, include_archived: bool = False) -> list[CloydSmithJob]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM cloyd_smith_jobs
                WHERE status IN (?, ?, ?, ?)
                ORDER BY completed_at DESC, updated_at DESC
                LIMIT ?
                """,
                (
                    CloydSmithJobStatus.VERIFIED.value,
                    CloydSmithJobStatus.DONE.value,
                    CloydSmithJobStatus.BLOCKED.value,
                    CloydSmithJobStatus.STOPPED.value,
                    max(1, min(limit, 100)),
                ),
            ).fetchall()
        jobs = [_job_from_row(row) for row in rows]
        if not include_archived:
            jobs = [job for job in jobs if not job_is_archived(job)]
        return jobs[: max(1, min(limit, 100))]

    def update(self, job_id: str, update: CloydSmithJobUpdate) -> CloydSmithJob:
        current = self.get(job_id)
        status = update.status or current.status
        completed_at = current.completed_at
        if status in {
            CloydSmithJobStatus.BLOCKED,
            CloydSmithJobStatus.DONE,
            CloydSmithJobStatus.VERIFIED,
            CloydSmithJobStatus.STOPPED,
            CloydSmithJobStatus.STALE,
        }:
            completed_at = datetime.now(UTC)
        elif current.status in {
            CloydSmithJobStatus.BLOCKED,
            CloydSmithJobStatus.DONE,
            CloydSmithJobStatus.VERIFIED,
            CloydSmithJobStatus.STOPPED,
            CloydSmithJobStatus.STALE,
        }:
            completed_at = None
        updated = current.model_copy(
            update={
                "status": status,
                "iteration": update.iteration if update.iteration is not None else current.iteration,
                "phase": update.phase if update.phase is not None else current.phase,
                "check_commands": update.check_commands if update.check_commands is not None else current.check_commands,
                "current_prompt": update.current_prompt if update.current_prompt is not None else current.current_prompt,
                "next_action": update.next_action if update.next_action is not None else current.next_action,
                "session_id": update.session_id if update.session_id is not None else current.session_id,
                "submission_id": update.submission_id if update.submission_id is not None else current.submission_id,
                "stop_intent": update.stop_intent if update.stop_intent is not None else current.stop_intent,
                "last_evidence": update.last_evidence if update.last_evidence is not None else current.last_evidence,
                "revision_evidence": update.revision_evidence if update.revision_evidence is not None else current.revision_evidence,
                "metadata": update.metadata if update.metadata is not None else current.metadata,
                "error": update.error if update.error is not None else current.error,
                "updated_at": datetime.now(UTC),
                "completed_at": completed_at,
            }
        )
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE cloyd_smith_jobs
                SET current_prompt = ?, status = ?, iteration = ?, phase = ?, check_commands_json = json(?), next_action = ?,
                    session_id = ?, submission_id = ?, stop_intent = ?,
                    last_evidence_json = json(?), revision_evidence_json = json(?),
                    metadata_json = json(?), error = ?, updated_at = ?,
                    completed_at = ?
                WHERE job_id = ?
                """,
                (
                    updated.current_prompt,
                    updated.status.value,
                    updated.iteration,
                    updated.phase,
                    json.dumps(updated.check_commands),
                    updated.next_action,
                    updated.session_id,
                    updated.submission_id,
                    updated.stop_intent,
                    json.dumps(updated.last_evidence or {}),
                    json.dumps(updated.revision_evidence or {}),
                    json.dumps(updated.metadata),
                    updated.error,
                    _iso(updated.updated_at),
                    _iso(updated.completed_at) if updated.completed_at else None,
                    job_id,
                ),
            )
        return updated

    def add_event(self, job_id: str, event_type: str, payload: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO cloyd_smith_job_events (event_id, job_id, event_type, payload_json, created_at)
                VALUES (?, ?, ?, json(?), ?)
                """,
                (str(uuid.uuid4()), job_id, event_type, json.dumps(payload), _iso(datetime.now(UTC))),
            )

    def events(self, job_id: str, *, limit: int = 25) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT event_type, payload_json, created_at
                FROM cloyd_smith_job_events
                WHERE job_id = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (job_id, max(1, min(limit, 200))),
            ).fetchall()
        return [
            {"event_type": row["event_type"], "payload": _decode(row["payload_json"], {}), "created_at": row["created_at"]}
            for row in rows
        ]

    def record_heartbeat(self, heartbeat: AgentRunHeartbeat) -> AgentRunHeartbeat:
        existing = self.get_heartbeat(heartbeat.job_id)
        started_at = heartbeat.started_at or (existing.started_at if existing else heartbeat.updated_at)
        last_activity_at = heartbeat.last_activity_at or (existing.last_activity_at if existing else heartbeat.updated_at)
        last_verified_progress_at = heartbeat.last_verified_progress_at or (existing.last_verified_progress_at if existing else None)
        if heartbeat.state == CloydSmithJobStatus.VERIFIED.value and last_verified_progress_at is None:
            last_verified_progress_at = heartbeat.updated_at
        stored = heartbeat.model_copy(
            update={
                "started_at": started_at,
                "last_activity_at": last_activity_at,
                "last_verified_progress_at": last_verified_progress_at,
            }
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO cloyd_smith_run_heartbeats (
                    job_id, agent, alias, session_id, state, phase, last_action,
                    last_message, last_error, working_directory, started_at,
                    updated_at, last_activity_at, last_verified_progress_at,
                    stale_after_seconds, stop_reason
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    agent = excluded.agent,
                    alias = excluded.alias,
                    session_id = excluded.session_id,
                    state = excluded.state,
                    phase = excluded.phase,
                    last_action = excluded.last_action,
                    last_message = excluded.last_message,
                    last_error = excluded.last_error,
                    working_directory = excluded.working_directory,
                    started_at = excluded.started_at,
                    updated_at = excluded.updated_at,
                    last_activity_at = excluded.last_activity_at,
                    last_verified_progress_at = excluded.last_verified_progress_at,
                    stale_after_seconds = excluded.stale_after_seconds,
                    stop_reason = excluded.stop_reason
                """,
                _heartbeat_values(stored),
            )
        return stored

    def get_heartbeat(self, job_id: str) -> AgentRunHeartbeat | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM cloyd_smith_run_heartbeats WHERE job_id = ?", (job_id,)).fetchone()
        return _heartbeat_from_row(row) if row else None

    def heartbeat_is_stale(self, heartbeat: AgentRunHeartbeat, *, now: datetime | None = None) -> bool:
        checked_at = now or datetime.now(UTC)
        activity_at = heartbeat.last_activity_at or heartbeat.updated_at
        return (checked_at - activity_at).total_seconds() > heartbeat.stale_after_seconds

    def mark_stale_runs(self, *, now: datetime | None = None) -> list[AgentRunHeartbeat]:
        warnings: list[AgentRunHeartbeat] = []
        for job in self.list_active():
            heartbeat = self.get_heartbeat(job.job_id)
            if not heartbeat or job.status != CloydSmithJobStatus.RUNNING:
                continue
            if not self.heartbeat_is_stale(heartbeat, now=now):
                continue
            if heartbeat.phase == "no_activity_warning":
                continue
            updated = heartbeat.model_copy(
                update={
                    "state": CloydSmithJobStatus.RUNNING.value,
                    "phase": "no_activity_warning",
                    "last_action": "opencode_status",
                    "last_error": f"No meaningful progress observed for {heartbeat.stale_after_seconds} seconds; warning only.",
                    "updated_at": now or datetime.now(UTC),
                    "stop_reason": None,
                }
            )
            self.record_heartbeat(updated)
            self.update(
                job.job_id,
                CloydSmithJobUpdate(
                    status=CloydSmithJobStatus.RUNNING,
                    next_action="continue observing; warning is not proof of failure",
                    error=updated.last_error,
                    last_evidence={"heartbeat": heartbeat_summary(updated, now=now)},
                ),
            )
            self.add_event(job.job_id, "no_activity_warning", {"heartbeat": heartbeat_summary(updated, now=now)})
            warnings.append(updated)
        return warnings

    def status_rows(
        self,
        *,
        active_limit: int = 50,
        recent_limit: int = 10,
        now: datetime | None = None,
        include_archived: bool = False,
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for job in [
            *self.list_active(limit=active_limit, include_archived=include_archived),
            *self.list_recent_terminal(limit=recent_limit, include_archived=include_archived),
        ]:
            heartbeat = self.get_heartbeat(job.job_id)
            rows.append(job_status_summary(job, heartbeat=heartbeat, now=now))
        return rows

    def _ensure_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cloyd_smith_jobs (
                    job_id TEXT PRIMARY KEY,
                    objective TEXT NOT NULL,
                    smith_alias TEXT NOT NULL,
                    scope TEXT NOT NULL DEFAULT '',
                    acceptance_criteria_json TEXT NOT NULL DEFAULT '[]',
                    check_commands_json TEXT NOT NULL DEFAULT '[]',
                    current_prompt TEXT NOT NULL,
                    status TEXT NOT NULL,
                    iteration INTEGER NOT NULL DEFAULT 0,
                    phase TEXT NOT NULL DEFAULT 'queued',
                    created_by TEXT NOT NULL,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    next_action TEXT,
                    session_id TEXT,
                    submission_id TEXT,
                    stop_intent TEXT,
                    last_evidence_json TEXT,
                    revision_evidence_json TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    completed_at TEXT
                )
                """
            )
            self._ensure_column(conn, "cloyd_smith_jobs", "scope", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "cloyd_smith_jobs", "check_commands_json", "TEXT NOT NULL DEFAULT '[]'")
            self._ensure_column(conn, "cloyd_smith_jobs", "iteration", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "cloyd_smith_jobs", "phase", "TEXT NOT NULL DEFAULT 'queued'")
            self._ensure_column(conn, "cloyd_smith_jobs", "session_id", "TEXT")
            self._ensure_column(conn, "cloyd_smith_jobs", "submission_id", "TEXT")
            self._ensure_column(conn, "cloyd_smith_jobs", "stop_intent", "TEXT")
            self._ensure_column(conn, "cloyd_smith_jobs", "revision_evidence_json", "TEXT")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cloyd_smith_job_events (
                    event_id TEXT PRIMARY KEY,
                    job_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(job_id) REFERENCES cloyd_smith_jobs(job_id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cloyd_smith_run_heartbeats (
                    job_id TEXT PRIMARY KEY,
                    agent TEXT NOT NULL,
                    alias TEXT NOT NULL,
                    session_id TEXT,
                    state TEXT NOT NULL,
                    phase TEXT NOT NULL,
                    last_action TEXT NOT NULL,
                    last_message TEXT NOT NULL DEFAULT '',
                    last_error TEXT NOT NULL DEFAULT '',
                    working_directory TEXT NOT NULL DEFAULT '',
                    started_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    last_activity_at TEXT,
                    last_verified_progress_at TEXT,
                    stale_after_seconds INTEGER NOT NULL DEFAULT 300,
                    stop_reason TEXT,
                    FOREIGN KEY(job_id) REFERENCES cloyd_smith_jobs(job_id)
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cloyd_smith_jobs_status ON cloyd_smith_jobs(status, updated_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cloyd_smith_job_events_job ON cloyd_smith_job_events(job_id, created_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cloyd_smith_run_heartbeats_state ON cloyd_smith_run_heartbeats(state, updated_at)")
            self._ensure_column(conn, "cloyd_smith_run_heartbeats", "last_activity_at", "TEXT")
            self._ensure_column(conn, "cloyd_smith_run_heartbeats", "last_verified_progress_at", "TEXT")

    @staticmethod
    def _ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.database_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn


def _row_values(job: CloydSmithJob) -> tuple[object, ...]:
    return (
        job.job_id,
        job.objective,
        job.smith_alias,
        job.scope,
        json.dumps(job.acceptance_criteria),
        json.dumps(job.check_commands),
        job.current_prompt,
        job.status.value,
        job.iteration,
        job.phase,
        job.created_by,
        json.dumps(job.metadata),
        job.next_action,
        job.session_id,
        job.submission_id,
        job.stop_intent,
        json.dumps(job.last_evidence or {}),
        json.dumps(job.revision_evidence or {}),
        job.error,
        _iso(job.created_at),
        _iso(job.updated_at),
        _iso(job.completed_at) if job.completed_at else None,
    )


def _heartbeat_values(heartbeat: AgentRunHeartbeat) -> tuple[object, ...]:
    return (
        heartbeat.job_id,
        heartbeat.agent,
        heartbeat.alias,
        heartbeat.session_id,
        heartbeat.state,
        heartbeat.phase,
        heartbeat.last_action,
        heartbeat.last_message,
        heartbeat.last_error,
        heartbeat.working_directory,
        _iso(heartbeat.started_at or heartbeat.updated_at),
        _iso(heartbeat.updated_at),
        _iso(heartbeat.last_activity_at) if heartbeat.last_activity_at else None,
        _iso(heartbeat.last_verified_progress_at) if heartbeat.last_verified_progress_at else None,
        heartbeat.stale_after_seconds,
        heartbeat.stop_reason,
    )


def _job_from_row(row: sqlite3.Row) -> CloydSmithJob:
    return CloydSmithJob(
        job_id=row["job_id"],
        objective=row["objective"],
        smith_alias=row["smith_alias"],
        scope=row["scope"],
        acceptance_criteria=_decode(row["acceptance_criteria_json"], []),
        check_commands=_decode(row["check_commands_json"], []),
        current_prompt=row["current_prompt"],
        status=CloydSmithJobStatus(row["status"]),
        iteration=int(row["iteration"] or 0),
        phase=row["phase"],
        created_by=row["created_by"],
        metadata=_decode(row["metadata_json"], {}),
        next_action=row["next_action"],
        session_id=row["session_id"],
        submission_id=row["submission_id"],
        stop_intent=row["stop_intent"],
        last_evidence=_decode(row["last_evidence_json"], {}) if row["last_evidence_json"] else None,
        revision_evidence=_decode(row["revision_evidence_json"], {}) if row["revision_evidence_json"] else None,
        error=row["error"],
        created_at=_dt(row["created_at"]),
        updated_at=_dt(row["updated_at"]),
        completed_at=_dt(row["completed_at"]) if row["completed_at"] else None,
    )


def _heartbeat_from_row(row: sqlite3.Row) -> AgentRunHeartbeat:
    return AgentRunHeartbeat(
        job_id=row["job_id"],
        agent=row["agent"],
        alias=row["alias"],
        session_id=row["session_id"],
        state=row["state"],
        phase=row["phase"],
        last_action=row["last_action"],
        last_message=row["last_message"],
        last_error=row["last_error"],
        working_directory=row["working_directory"],
        started_at=_dt(row["started_at"]),
        updated_at=_dt(row["updated_at"]),
        last_activity_at=_dt(row["last_activity_at"]) if row["last_activity_at"] else None,
        last_verified_progress_at=_dt(row["last_verified_progress_at"]) if row["last_verified_progress_at"] else None,
        stale_after_seconds=row["stale_after_seconds"],
        stop_reason=row["stop_reason"],
    )


def heartbeat_summary(heartbeat: AgentRunHeartbeat, *, now: datetime | None = None) -> dict[str, Any]:
    checked_at = now or datetime.now(UTC)
    elapsed = int((checked_at - (heartbeat.started_at or heartbeat.updated_at)).total_seconds())
    process_age = int((checked_at - heartbeat.updated_at).total_seconds())
    activity_at = heartbeat.last_activity_at or heartbeat.updated_at
    activity_age = int((checked_at - activity_at).total_seconds())
    verified_at = heartbeat.last_verified_progress_at
    verified_age = int((checked_at - verified_at).total_seconds()) if verified_at else None
    stale = heartbeat.state == CloydSmithJobStatus.RUNNING.value and activity_age > heartbeat.stale_after_seconds
    return {
        "job_id": heartbeat.job_id,
        "agent": heartbeat.agent,
        "alias": heartbeat.alias,
        "session_id": heartbeat.session_id,
        "state": heartbeat.state,
        "phase": heartbeat.phase,
        "last_action": heartbeat.last_action,
        "last_message": heartbeat.last_message,
        "last_error": heartbeat.last_error,
        "working_directory": heartbeat.working_directory,
        "updated_at": heartbeat.updated_at.isoformat(),
        "process_heartbeat_at": heartbeat.updated_at.isoformat(),
        "last_activity_at": activity_at.isoformat(),
        "last_verified_progress_at": verified_at.isoformat() if verified_at else None,
        "elapsed_seconds": max(elapsed, 0),
        "heartbeat_age_seconds": max(process_age, 0),
        "last_activity_age_seconds": max(activity_age, 0),
        "verified_progress_age_seconds": max(verified_age, 0) if verified_age is not None else None,
        "stale_after_seconds": heartbeat.stale_after_seconds,
        "is_stale": stale,
        "stop_reason": heartbeat.stop_reason,
    }


def capture_revision_evidence(
    *,
    repository: str | Path | None = None,
    check_commands: list[str] | None = None,
    check_results: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Bind verification evidence to HEAD plus working-tree content."""
    repo = Path(repository or settings.repository_root).expanduser()

    def git(args: list[str], *, binary: bool = False) -> str | bytes:
        result = subprocess.run(
            ["git", *args],
            cwd=repo,
            check=False,
            capture_output=True,
            text=not binary,
        )
        if result.returncode != 0:
            stderr = result.stderr if isinstance(result.stderr, str) else result.stderr.decode("utf-8", errors="replace")
            raise RuntimeError(stderr.strip() or f"git {' '.join(args)} failed with {result.returncode}")
        return result.stdout

    head = str(git(["rev-parse", "HEAD"])).strip()
    status = str(git(["status", "--short"]))
    changed_files = [line[3:] for line in status.splitlines() if len(line) > 3]
    diff_binary = git(["diff", "--binary", "HEAD"], binary=True)
    assert isinstance(diff_binary, bytes)
    untracked_text = str(git(["ls-files", "--others", "--exclude-standard"]))
    untracked_files = [line for line in untracked_text.splitlines() if line.strip()]
    untracked_hashes: dict[str, str] = {}
    for relative in untracked_files:
        path = repo / relative
        if path.is_file():
            untracked_hashes[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    content_hasher = hashlib.sha256()
    content_hasher.update(diff_binary)
    for relative in sorted(untracked_hashes):
        content_hasher.update(relative.encode("utf-8"))
        content_hasher.update(untracked_hashes[relative].encode("ascii"))
    return {
        "repository": str(repo),
        "head": head,
        "status": status,
        "changed_files": changed_files,
        "tracked_diff_sha256": hashlib.sha256(diff_binary).hexdigest(),
        "untracked_file_sha256": untracked_hashes,
        "working_tree_sha256": content_hasher.hexdigest(),
        "check_commands": check_commands or [],
        "check_results": check_results or [],
        "captured_at": datetime.now(UTC).isoformat(),
    }


def expected_smith_alias(job: CloydSmithJob) -> str | None:
    metadata = job.metadata if isinstance(job.metadata, dict) else {}
    explicit_alias = metadata.get("alias")
    if isinstance(explicit_alias, str) and explicit_alias.strip() in {"atlas-dashboard", "freyja-code"}:
        return explicit_alias.strip()
    haystack = "\n".join(
        str(item or "")
        for item in (
            job.objective,
            job.current_prompt,
            metadata.get("source_directory"),
            metadata.get("url"),
            metadata.get("repository"),
        )
    ).lower()
    if "/home/joe/cloyd-services" in haystack or "atlas dashboard" in haystack or "atlas.tail" in haystack:
        return "atlas-dashboard"
    return None


def job_status_summary(
    job: CloydSmithJob,
    *,
    heartbeat: AgentRunHeartbeat | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    hb = heartbeat_summary(heartbeat, now=now) if heartbeat else None
    state = hb["state"] if hb else job.status.value
    last_action = hb["last_action"] if hb else (job.next_action or "")
    last_message = hb["last_message"] if hb else ""
    error = (hb["last_error"] if hb else "") or job.error
    elapsed_seconds = hb["elapsed_seconds"] if hb else int(((now or datetime.now(UTC)) - job.created_at).total_seconds())
    next_action = job.next_action or "inspect_recent_events"
    if state == "unknown":
        next_action = "telemetry unavailable; freeze dispatch and reconcile OpenCode before deciding outcome"
    elif state == "stale":
        next_action = "inspect OpenCode output, then restart or stop the job"
    elif hb and hb["phase"] == "no_activity_warning":
        next_action = "continue observing; no-activity warning is not proof of failure"
    elif job.status == CloydSmithJobStatus.QUEUED:
        next_action = (
            "ensure the local cloyd-smith loop daemon is running"
            if elapsed_seconds > 60
            else (job.next_action or "waiting for daemon pickup")
        )
    elif job.status == CloydSmithJobStatus.NEEDS_REVIEW:
        next_action = job.next_action or "review Smith evidence and mark done or queue follow-up"
        if "INFERENCE_QUEUE_TIMEOUT" in last_message:
            next_action = "do not mark done; evidence is timeout-only, so send one bounded follow-up or mark blocked"
    elif job.status == CloydSmithJobStatus.VERIFYING:
        next_action = job.next_action or "run independent checks and bind evidence to the current revision"
    elif job.status == CloydSmithJobStatus.VERIFIED:
        next_action = job.next_action or "verified by independent checks; report evidence"
    elif job.status == CloydSmithJobStatus.NEEDS_ATTENTION:
        next_action = job.next_action or "checks failed or acceptance is unmet; repair in the same Smith session or ask for input"
    elif job.status == CloydSmithJobStatus.WAITING_FOR_INPUT:
        next_action = (
            job.next_action
            if job.next_action and job.next_action not in {"send_to_smith", "check_smith_output", "await_smith_send_result"}
            else "operator or model input required before continuing"
        )
    elif job.status == CloydSmithJobStatus.STOPPING:
        next_action = job.next_action or "confirm worker termination before allowing restart"
    elif job.status in {CloydSmithJobStatus.BLOCKED, CloydSmithJobStatus.STOPPED}:
        next_action = job.next_action or "operator review required"
        if job.status == CloydSmithJobStatus.BLOCKED and job.next_action == "blocked_pending_new_prompt_or_runtime_fix":
            next_action = "draft a sharper replacement job with verifiable acceptance criteria, or leave blocked with this reason visible"
        if job.status == CloydSmithJobStatus.BLOCKED and job.next_action == "inspect_or_queue_suggested_replacement_after_busy_timeout":
            next_action = "Smith busy timeout stopped the runtime; inspect evidence before retrying or queue a smaller replacement"
        if (
            job.status == CloydSmithJobStatus.BLOCKED
            and "timed out" in (error or "").lower()
            and job.next_action != "inspect_or_stop_opencode_session_before_retry"
            and job.next_action != "blocked_pending_new_prompt_or_runtime_fix"
            and job.next_action != "inspect_or_queue_suggested_replacement_after_busy_timeout"
        ):
            next_action = "OpenCode health is separate; if healthy, use one bounded Retry, otherwise inspect runtime logs"
    retry = job.metadata.get("retry") if isinstance(job.metadata, dict) else {}
    retry_attempts = retry.get("attempts", 0) if isinstance(retry, dict) else 0
    follow_up = job.metadata.get("follow_up") if isinstance(job.metadata, dict) else {}
    follow_up_attempts = follow_up.get("attempts", 0) if isinstance(follow_up, dict) else 0
    repair = job.metadata.get("repair") if isinstance(job.metadata, dict) else {}
    repair_attempts = repair.get("attempts", 0) if isinstance(repair, dict) else 0
    runtime_reset = job.metadata.get("runtime_reset") if isinstance(job.metadata, dict) else {}
    runtime_reset_attempts = runtime_reset.get("attempts", 0) if isinstance(runtime_reset, dict) else 0
    archive = job_archive_info(job)
    archived = archive.get("archived") is True
    expected_alias = expected_smith_alias(job)
    alias_mismatch = bool(expected_alias and expected_alias != job.smith_alias)
    if retry_attempts >= 3:
        next_action = "retry limit reached; inspect error/output and change prompt or runtime before requeueing"
    if follow_up_attempts >= 3 and job.status in {CloydSmithJobStatus.NEEDS_REVIEW, CloydSmithJobStatus.NEEDS_ATTENTION, CloydSmithJobStatus.BLOCKED, CloydSmithJobStatus.STALE}:
        next_action = "bounded follow-up limit reached; mark done only with evidence or mark blocked with reason"
    if repair_attempts >= 5 and job.status in {CloydSmithJobStatus.NEEDS_ATTENTION, CloydSmithJobStatus.BLOCKED, CloydSmithJobStatus.STALE}:
        next_action = "repair limit reached; request operator attention"
    if alias_mismatch and job.status not in {CloydSmithJobStatus.DONE, CloydSmithJobStatus.STOPPED}:
        next_action = f"wrong Smith alias for target; reroute or create a new job with smith_alias={expected_alias}"
    suggested_prompt = ""
    replacement_prompt = ""
    replacement_depth = replacement_chain_depth(job.metadata)
    repeated_busy_timeout = (
        job.status == CloydSmithJobStatus.BLOCKED
        and job.next_action == "inspect_or_queue_suggested_replacement_after_busy_timeout"
        and replacement_depth >= 2
    )
    if repeated_busy_timeout:
        next_action = "repeated Smith busy timeouts; inspect or reset OpenCode runtime before queueing more replacements"
    if repeated_busy_timeout and runtime_reset_attempts >= 1:
        next_action = "runtime reset completed; use one bounded Retry only if the prompt is still worth running"
    if next_action == "draft a sharper replacement job with verifiable acceptance criteria, or leave blocked with this reason visible":
        suggested_prompt = replacement_job_prompt(job, heartbeat=heartbeat, error=error)
        replacement_prompt = bounded_replacement_prompt(job, heartbeat=heartbeat, error=error)
    elif next_action == "Smith busy timeout stopped the runtime; inspect evidence before retrying or queue a smaller replacement" and not repeated_busy_timeout:
        suggested_prompt = replacement_job_prompt(job, heartbeat=heartbeat, error=error)
        replacement_prompt = bounded_replacement_prompt(job, heartbeat=heartbeat, error=error, mode="smaller_after_busy_timeout")
    checked_at = now or datetime.now(UTC)
    verified_progress_at = hb["last_verified_progress_at"] if hb else None
    verified_progress_age_seconds = hb["verified_progress_age_seconds"] if hb else None
    if not verified_progress_at and job.status == CloydSmithJobStatus.VERIFIED and isinstance(job.revision_evidence, dict):
        captured_at = str(job.revision_evidence.get("captured_at") or "")
        if captured_at:
            try:
                captured_dt = _dt(captured_at)
                verified_progress_at = captured_dt.isoformat()
                verified_progress_age_seconds = max(int((checked_at - captured_dt).total_seconds()), 0)
            except ValueError:
                verified_progress_at = captured_at
    return {
        "job_id": job.job_id,
        "agent": heartbeat.agent if heartbeat else "smith",
        "alias": heartbeat.alias if heartbeat else job.smith_alias,
        "session_id": job.session_id or (heartbeat.session_id if heartbeat else None),
        "submission_id": job.submission_id,
        "state": state,
        "job_status": job.status.value,
        "iteration": job.iteration,
        "job_phase": job.phase,
        "phase": hb["phase"] if hb else job.status.value,
        "last_action": last_action,
        "last_message": last_message,
        "last_error": error,
        "working_directory": hb["working_directory"] if hb else "",
        "updated_at": (heartbeat.updated_at if heartbeat else job.updated_at).isoformat(),
        "process_heartbeat_at": hb["process_heartbeat_at"] if hb else job.updated_at.isoformat(),
        "heartbeat_age_seconds": hb["heartbeat_age_seconds"] if hb else int((checked_at - job.updated_at).total_seconds()),
        "last_activity_at": hb["last_activity_at"] if hb else job.updated_at.isoformat(),
        "last_activity_age_seconds": hb["last_activity_age_seconds"] if hb else int((checked_at - job.updated_at).total_seconds()),
        "last_verified_progress_at": verified_progress_at,
        "verified_progress_age_seconds": verified_progress_age_seconds,
        "elapsed_seconds": elapsed_seconds,
        "stale_after_seconds": hb["stale_after_seconds"] if hb else None,
        "is_stale": bool(hb and hb["is_stale"]),
        "stop_reason": hb["stop_reason"] if hb else None,
        "stop_intent": job.stop_intent,
        "objective": job.objective,
        "scope": job.scope,
        "acceptance_criteria": job.acceptance_criteria,
        "check_commands": job.check_commands,
        "revision_evidence": job.revision_evidence,
        "metadata": job.metadata,
        "archived": archived,
        "archive": archive,
        "archived_at": archive.get("archived_at") if archived else None,
        "retry_attempts": retry_attempts,
        "follow_up_attempts": follow_up_attempts,
        "repair_attempts": repair_attempts,
        "runtime_reset_attempts": runtime_reset_attempts,
        "expected_alias": expected_alias,
        "alias_mismatch": alias_mismatch,
        "next_action": next_action,
        "suggested_prompt": suggested_prompt,
        "replacement_prompt": replacement_prompt,
    }


def loop_status_payload(store: CloydSmithJobStore | None = None, *, show_archived: bool = False) -> dict[str, Any]:
    """Return the canonical operator status for the Cloyd-Smith loop."""
    store = store or CloydSmithJobStore()
    store.mark_stale_runs()
    all_runs = store.status_rows(active_limit=50, recent_limit=100, include_archived=True)
    archived_count = sum(1 for run in all_runs if agent_run_is_archived(run))
    hidden_terminal_count = sum(1 for run in all_runs if agent_run_is_archived(run) or agent_run_is_hidden_terminal(run))
    if show_archived:
        runs = [run for run in all_runs if agent_run_is_archived(run) or not agent_run_is_hidden_terminal(run)]
    else:
        runs = [run for run in all_runs if not agent_run_is_archived(run) and not agent_run_is_hidden_terminal(run)]
    supervisor = read_supervisor_heartbeat(store.database_path)
    visible_statuses = [_visible_run_status(run) for run in runs]
    queue = {
        "queued": sum(1 for status in visible_statuses if status == "queued"),
        "running": sum(1 for status in visible_statuses if status == "running"),
        "unknown": sum(1 for status in visible_statuses if status == "unknown"),
        "waiting_for_input": sum(1 for status in visible_statuses if status == "waiting_for_input"),
        "verifying": sum(1 for status in visible_statuses if status == "verifying"),
        "verified": sum(1 for status in visible_statuses if status == "verified"),
        "needs_attention": sum(1 for status in visible_statuses if status == "needs_attention"),
        "needs_review": sum(1 for status in visible_statuses if status == "needs_review"),
        "blocked": sum(1 for status in visible_statuses if status == "blocked"),
        "stale": sum(1 for run, status in zip(runs, visible_statuses) if status == "stale" or run.get("is_stale")),
        "done": sum(1 for status in visible_statuses if status == "done"),
        "stopping": sum(1 for status in visible_statuses if status == "stopping"),
        "stopped": sum(1 for status in visible_statuses if status == "stopped"),
    }
    active_count = (
        queue["queued"]
        + queue["running"]
        + queue["unknown"]
        + queue["waiting_for_input"]
        + queue["verifying"]
        + queue["needs_attention"]
        + queue["needs_review"]
        + queue["stale"]
        + queue["stopping"]
    )
    attention_count = queue["unknown"] + queue["waiting_for_input"] + queue["needs_attention"] + queue["needs_review"] + queue["blocked"] + queue["stale"]
    terminal_count = queue["verified"] + queue["done"] + queue["blocked"] + queue["stopped"]
    cycle = simple_loop_cycle(queue, supervisor=supervisor)
    return {
        "ok": True,
        "canonical_ledger": str(store.database_path),
        "supervisor": supervisor,
        "cycle": cycle,
        "active_count": active_count,
        "attention_count": attention_count,
        "terminal_count": terminal_count,
        "hidden_terminal_count": hidden_terminal_count,
        "archived_count": archived_count,
        "show_archived": show_archived,
        "queue": queue,
        "diagnostics": agent_runs_diagnostics(runs, supervisor=supervisor),
        "runs": runs,
    }


def simple_loop_cycle(queue: dict[str, int], *, supervisor: dict[str, Any] | None = None) -> dict[str, Any]:
    model = ["check_for_work", "do_bounded_work", "finish_or_block", "report_result", "repeat"]
    if supervisor and not supervisor.get("ok"):
        current_step = "report_result"
        summary = "Supervisor heartbeat is not healthy; report that the loop cannot be trusted until it is restarted or inspected."
    elif int(queue.get("unknown") or 0):
        current_step = "report_result"
        summary = "OpenCode telemetry is unknown; freeze new dispatch and reconcile the worker before deciding success or failure."
    elif int(queue.get("needs_attention") or 0) or int(queue.get("waiting_for_input") or 0) or int(queue.get("blocked") or 0) or int(queue.get("stale") or 0) or int(queue.get("needs_review") or 0):
        current_step = "report_result"
        summary = "Work reached an attention, review, stale, or blocked outcome; report it clearly before doing more."
    elif int(queue.get("verifying") or 0):
        current_step = "finish_or_block"
        summary = "Smith finished a turn; the controller is running independent checks before deciding outcome."
    elif int(queue.get("running") or 0):
        current_step = "do_bounded_work"
        summary = "Smith/OpenCode is working a bounded unit; the supervisor will poll, harvest output, or stop it on timeout."
    elif int(queue.get("queued") or 0):
        current_step = "check_for_work"
        summary = "Queued work is waiting; the next supervisor tick should pick up one bounded unit."
    else:
        current_step = "check_for_work"
        summary = "No queued or active work; the supervisor should keep checking quietly."
    return {
        "model": model,
        "current_step": current_step,
        "summary": summary,
        "independent": bool(supervisor and supervisor.get("ok")),
    }


def enrich_loop_status_with_runtime(payload: dict[str, Any], runtime: dict[str, Any]) -> dict[str, Any]:
    """Attach OpenCode runtime health and flag work not represented in the ledger."""
    enriched = dict(payload)
    diagnostics = list(enriched.get("diagnostics") or [])
    enriched["runtime"] = runtime
    queue = enriched.get("queue") if isinstance(enriched.get("queue"), dict) else {}
    running_jobs = int(queue.get("running") or 0)
    runtime_active = int(runtime.get("session_count") or 0) if runtime.get("ok") else 0
    if not runtime.get("ok"):
        diagnostics.insert(
            0,
            {
                "level": "blocked",
                "title": "OpenCode runtime unhealthy",
                "detail": f"OpenCode health check failed: {runtime.get('error') or runtime}. The loop can queue work, but Smith cannot execute until runtime is healthy.",
            },
        )
    elif runtime_active > running_jobs:
        cycle = dict(enriched.get("cycle") or {})
        cycle["current_step"] = "report_result"
        cycle["summary"] = "OpenCode is busy outside the durable ledger; report the exception before trusting the quiet queue."
        cycle["runtime_exception"] = "opencode_busy_outside_ledger"
        enriched["cycle"] = cycle
        diagnostics.insert(
            0,
            {
                "level": "review",
                "title": "OpenCode busy outside ledger",
                "detail": f"OpenCode reports {runtime_active} active session(s), but the Cloyd-Smith ledger has {running_jobs} running job(s). Inspect or stop the orphan session, or requeue the work through the durable loop.",
            },
        )
    elif running_jobs > 0 and runtime_active == 0:
        diagnostics.insert(
            0,
            {
                "level": "review",
                "title": "Ledger running but runtime idle",
                "detail": "The ledger has running job(s), but OpenCode reports no active session. The supervisor should harvest output or mark the job for review on its next pass.",
            },
        )
    enriched["diagnostics"] = diagnostics
    return enriched


def _visible_run_status(run: dict[str, Any]) -> str:
    state = str(run.get("state") or "")
    if state in {
        "running",
        "unknown",
        "waiting_for_input",
        "verifying",
        "verified",
        "needs_attention",
        "needs_review",
        "blocked",
        "stale",
        "done",
        "stopping",
        "stopped",
        "queued",
    }:
        return state
    return str(run["job_status"])


def agent_run_is_hidden_terminal(run: dict[str, Any]) -> bool:
    if agent_run_is_archived(run):
        return True
    if run.get("job_status") != "stopped":
        return False
    if run.get("phase") == "cleared" or run.get("stop_reason") == "cleared_from_monitor":
        return True
    if run.get("phase") == "superseded" or run.get("stop_reason") == "superseded":
        return True
    return str(run.get("next_action") or "").startswith("superseded_by:")


def agent_run_is_archived(run: dict[str, Any]) -> bool:
    if run.get("archived") is True:
        return True
    archive = run.get("archive")
    return isinstance(archive, dict) and archive.get("archived") is True


def agent_runs_diagnostics(runs: list[dict[str, Any]], *, supervisor: dict[str, Any] | None = None) -> list[dict[str, str]]:
    diagnostics: list[dict[str, str]] = []
    if supervisor and not supervisor.get("ok"):
        diagnostics.append(
            {
                "level": "blocked",
                "title": "Supervisor heartbeat stale",
                "detail": f"Cloyd-Smith loop heartbeat is {supervisor.get('status')}; restart or inspect the LaunchAgent before trusting idle queue state.",
            }
        )
    if any(run.get("state") == "unknown" for run in runs):
        diagnostics.append(
            {
                "level": "blocked",
                "title": "OpenCode telemetry unknown",
                "detail": "A running job lost trustworthy OpenCode telemetry. New dispatch should stay frozen until the session is reconciled from status/output snapshots.",
            }
        )
    alias_mismatches = [
        run
        for run in runs
        if run.get("alias_mismatch") and run.get("job_status") not in {"done", "stopped"}
    ]
    if alias_mismatches:
        expected = ", ".join(f"{run.get('job_id')} -> {run.get('expected_alias')}" for run in alias_mismatches[:3])
        diagnostics.append(
            {
                "level": "blocked",
                "title": "Wrong Smith alias",
                "detail": f"Jobs are assigned to the wrong worker for their target: {expected}. Reroute or create a new job with the expected alias before retrying.",
            }
        )
    retrying = [
        run
        for run in runs
        if int(run.get("retry_attempts") or 0) >= 2 and run.get("job_status") not in {"done", "stopped"}
    ]
    if retrying:
        diagnostics.append(
            {
                "level": "blocked",
                "title": "Retry attempts accumulating",
                "detail": "One or more jobs have been retried at least twice. Stop blind retries; inspect the OpenCode error/output and tighten the next prompt or runtime before trying again.",
            }
        )
    followed_up = [run for run in runs if int(run.get("follow_up_attempts") or 0) >= 3 and run.get("job_status") in {"needs_review", "needs_attention", "blocked", "stale"}]
    if followed_up:
        diagnostics.append(
            {
                "level": "review",
                "title": "Follow-up limit reached",
                "detail": "One or more jobs have reached the limit of three bounded follow-ups. Mark done only with evidence, otherwise mark blocked with a concrete reason.",
            }
        )
    if any(run["job_status"] == "blocked" and run.get("phase") == "send_failed" for run in runs):
        diagnostics.append(
            {
                "level": "blocked",
                "title": "OpenCode send failed",
                "detail": "At least one job could not be handed to Smith. Use Retry after confirming the OpenCode runtime is healthy, or leave it blocked with the error visible.",
            }
        )
    if any(run["job_status"] == "blocked" and run.get("phase") == "smith_busy_timeout" for run in runs):
        diagnostics.append(
            {
                "level": "blocked",
                "title": "Smith busy timeout",
                "detail": "A bounded Smith job stayed busy past the max window and the loop stopped the OpenCode runtime. Inspect the visible error before retrying or queueing a smaller replacement.",
            }
        )
    if any("repeated Smith busy timeouts" in str(run.get("next_action") or "") and int(run.get("runtime_reset_attempts") or 0) == 0 for run in runs):
        diagnostics.append(
            {
                "level": "blocked",
                "title": "OpenCode runtime inspection needed",
                "detail": "Repeated smaller replacements are timing out before producing output. Stop queueing replacements and inspect or reset the OpenCode runtime/session.",
            }
        )
    if any(int(run.get("runtime_reset_attempts") or 0) >= 1 and run.get("job_status") == "blocked" for run in runs):
        diagnostics.append(
            {
                "level": "review",
                "title": "Runtime reset completed",
                "detail": "OpenCode was reset after busy timeouts. A single bounded Retry is available if the job is still worth running; otherwise leave it blocked with the visible reason.",
            }
        )
    if any("INFERENCE_QUEUE_TIMEOUT" in str(run.get("last_message") or "") for run in runs):
        diagnostics.append(
            {
                "level": "review",
                "title": "Inference queue timeout evidence",
                "detail": "Review jobs include timeout evidence. Do not mark them done unless the output also proves the requested objective, diff, and verification.",
            }
        )
    if any(run["job_status"] == "blocked" and run.get("next_action") == "draft a sharper replacement job with verifiable acceptance criteria, or leave blocked with this reason visible" for run in runs):
        diagnostics.append(
            {
                "level": "blocked",
                "title": "Sharper replacement needed",
                "detail": "A blocked job has insufficient evidence for its broad objective. Do not retry blindly; draft a smaller replacement with explicit files, expected evidence, and verification steps.",
            }
        )
    if any(run["job_status"] == "needs_review" for run in runs):
        diagnostics.append(
            {
                "level": "review",
                "title": "Human or Cloyd review required",
                "detail": "Needs-review jobs are idle and waiting for evidence review. Mark Done only after evidence matches the objective; otherwise send one bounded follow-up or mark blocked.",
            }
        )
    if any(run["job_status"] == "blocked" for run in runs):
        diagnostics.append(
            {
                "level": "blocked",
                "title": "Blocked jobs need review",
                "detail": "At least one job is blocked without an automatic queue-clearing action. Inspect the reason, then create a sharper replacement job or leave it blocked with the reason visible.",
            }
        )
    if not diagnostics and any(run["job_status"] in {"queued", "running"} for run in runs):
        diagnostics.append(
            {
                "level": "review",
                "title": "Work in progress",
                "detail": "A job is queued or running. Wait for output_ready, needs_review, blocked, or stale before taking a queue-clearing action.",
            }
        )
    if not diagnostics:
        diagnostics.append(
            {
                "level": "ok",
                "title": "Loop quiet",
                "detail": "No blocked, stale, or review jobs are visible in the canonical ledger.",
            }
        )
    return diagnostics


def replacement_chain_depth(metadata: dict[str, Any] | None) -> int:
    depth = 0
    current: Any = metadata
    while isinstance(current, dict):
        if current.get("source") in {"agent-runs-suggested-replacement", "cloyd_smith_replace", "agent-runs-replacement"}:
            depth += 1
        current = current.get("parent_metadata")
    return depth


def replacement_job_prompt(
    job: CloydSmithJob,
    *,
    heartbeat: AgentRunHeartbeat | None = None,
    error: str | None = None,
) -> str:
    metadata = json.dumps(job.metadata or {}, sort_keys=True)
    working_directory = heartbeat.working_directory if heartbeat else ""
    return "\n".join(
        [
            "Cloyd, use the canonical Agent Runs monitor as source of truth and do not start a fresh OpenCode session just to inspect this old job.",
            "This job is blocked because its evidence is too weak or timeout-only for the original broad objective.",
            f"blocked_job_id: {job.job_id}",
            f"blocked_objective: {job.objective}",
            f"blocked_reason: {error or job.error or ''}",
            f"working_directory: {working_directory}",
            f"metadata: {metadata}",
            "Use http://100.115.228.56:8000/agent-runs/api/status as the source of truth.",
            "Draft a smaller replacement job that can clear the queue without blind retrying.",
            "The replacement must include:",
            "- exact target files or service URL",
            "- at most one small reversible change or one read-only inspection",
            "- expected evidence: diff or explicit no-change reason",
            "- verification steps and served-page/test evidence",
            "- the Smith/OpenCode alias to use if known",
            "Tell me the replacement prompt to submit, or say this should remain blocked and why.",
        ]
    )


def bounded_replacement_prompt(
    job: CloydSmithJob,
    *,
    heartbeat: AgentRunHeartbeat | None = None,
    error: str | None = None,
    mode: str = "default",
) -> str:
    metadata = json.dumps(job.metadata or {}, sort_keys=True)
    working_directory = heartbeat.working_directory if heartbeat else ""
    lines = [
            "Smith, this is a bounded replacement for a blocked Cloyd-Smith job. Do not retry the old session and do not broaden the task.",
            f"blocked_job_id: {job.job_id}",
            f"blocked_objective: {job.objective}",
            f"blocked_reason: {error or job.error or ''}",
            f"working_directory: {working_directory}",
            f"metadata: {metadata}",
            "Task:",
    ]
    if mode == "smaller_after_busy_timeout":
        lines.extend(
            [
                "- The previous bounded job hit a Smith busy timeout. Make this replacement smaller than the timed-out job.",
                "- Perform only one read-only check against the most specific file or URL named in the blocked reason.",
                "- Do not run broad searches, dependency installs, dev servers, or multi-file inspections.",
            ]
        )
    lines.extend(
        [
            "- Perform one read-only inventory of the exact files, service URL, or narrow surface named above.",
            "- If the blocked reason names files, inspect only those files unless one adjacent route/module file is required to understand them.",
            "- Use .venv/bin/python or python3 for Python checks; do not call bare python.",
            "- Do not edit files, start broad implementation work, or create a new unrelated session.",
            "Acceptance criteria:",
            "- Report the files or URL inspected.",
            "- State whether any existing change is present.",
            "- Name the smallest safe next task, or say no action is needed.",
            "- Include verification evidence or the exact reason verification was not possible.",
        ]
    )
    return "\n".join(lines)


def _decode(value: str | None, fallback: Any) -> Any:
    if not value:
        return fallback
    decoded = json.loads(value)
    return decoded if isinstance(decoded, type(fallback)) else fallback


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat()
