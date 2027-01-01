import sqlite3
import threading
import uuid
import hashlib
import secrets
import string
from datetime import datetime, timedelta, timezone
from pathlib import Path

from freyja.config import settings
from freyja.road_mode.models import BatchJob, BatchJobCreate, PlaybackState, PlaybackUpdate

_LOCK = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class RoadModeStore:
    def __init__(self, database_path: str | None = None) -> None:
        self.database_path = database_path or settings.road_mode_database_path
        self._initialized = False

    def _connect(self) -> sqlite3.Connection:
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.database_path, check_same_thread=False)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    def initialize(self) -> None:
        with _LOCK:
            if self._initialized:
                return
            with self._connect() as connection:
                connection.executescript("""
                    CREATE TABLE IF NOT EXISTS playback (
                        item_id TEXT PRIMARY KEY, source TEXT NOT NULL, title TEXT NOT NULL,
                        chapter INTEGER NOT NULL, position_seconds REAL NOT NULL,
                        duration_seconds REAL, updated_at TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS batch_jobs (
                        job_id TEXT PRIMARY KEY, kind TEXT NOT NULL, source TEXT NOT NULL,
                        source_url TEXT NOT NULL, title TEXT NOT NULL,
                        source_language TEXT NOT NULL, target_language TEXT,
                        status TEXT NOT NULL, checkpoint_chapter INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_road_jobs_status_created
                        ON batch_jobs(status, created_at);
                    CREATE TABLE IF NOT EXISTS pairing_codes (
                        code_hash TEXT PRIMARY KEY, expires_at TEXT NOT NULL,
                        created_at TEXT NOT NULL, used_at TEXT
                    );
                    CREATE TABLE IF NOT EXISTS device_tokens (
                        token_hash TEXT PRIMARY KEY, device_name TEXT NOT NULL,
                        created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
                        last_used_at TEXT, revoked_at TEXT
                    );
                """)
            self._initialized = True

    def save_playback(self, update: PlaybackUpdate) -> PlaybackState:
        self.initialize()
        now = _now()
        with _LOCK, self._connect() as connection:
            connection.execute("""
                INSERT INTO playback VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(item_id) DO UPDATE SET source=excluded.source, title=excluded.title,
                    chapter=excluded.chapter, position_seconds=excluded.position_seconds,
                    duration_seconds=excluded.duration_seconds, updated_at=excluded.updated_at
            """, (update.item_id, update.source, update.title, update.chapter,
                  update.position_seconds, update.duration_seconds, now))
        return PlaybackState(**update.model_dump(), updated_at=datetime.fromisoformat(now))

    def get_playback(self, item_id: str) -> PlaybackState | None:
        self.initialize()
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM playback WHERE item_id = ?", (item_id,)).fetchone()
        return PlaybackState(**dict(row)) if row else None

    def enqueue(self, request: BatchJobCreate, max_queued: int | None = None) -> BatchJob:
        self.initialize()
        limit = max_queued if max_queued is not None else settings.road_mode_max_queued_jobs
        now = _now()
        with _LOCK, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute("""
                SELECT * FROM batch_jobs WHERE kind=? AND source_url=? AND
                COALESCE(target_language, '')=COALESCE(?, '') AND status IN ('queued','running','paused','complete')
                ORDER BY created_at DESC LIMIT 1
            """, (request.kind, str(request.source_url), request.target_language)).fetchone()
            if existing:
                return BatchJob(**dict(existing))
            queued = connection.execute(
                "SELECT COUNT(*) FROM batch_jobs WHERE status IN ('queued','running','paused')"
            ).fetchone()[0]
            if queued >= max(1, limit):
                raise ValueError("Road Mode batch queue is full")
            job_id = str(uuid.uuid4())
            connection.execute("""
                INSERT INTO batch_jobs VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', 0, ?, ?)
            """, (job_id, request.kind, request.source, str(request.source_url), request.title,
                  request.source_language, request.target_language, now, now))
            row = connection.execute("SELECT * FROM batch_jobs WHERE job_id=?", (job_id,)).fetchone()
        return BatchJob(**dict(row))

    def list_jobs(self, limit: int = 50) -> list[BatchJob]:
        self.initialize()
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM batch_jobs ORDER BY created_at DESC LIMIT ?", (max(1, min(limit, 100)),)
            ).fetchall()
        return [BatchJob(**dict(row)) for row in rows]

    def claim_next_if_idle(self, *, interactive_busy: bool, model_busy: bool) -> BatchJob | None:
        """Atomically claim work only when foreground activity is absent."""
        if interactive_busy or model_busy or not settings.road_mode_batch_enabled:
            return None
        self.initialize()
        now = _now()
        with _LOCK, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM batch_jobs WHERE status IN ('queued','paused') ORDER BY created_at LIMIT 1"
            ).fetchone()
            if row is None:
                connection.commit()
                return None
            connection.execute(
                "UPDATE batch_jobs SET status='running', updated_at=? WHERE job_id=?",
                (now, row["job_id"]),
            )
            connection.commit()
            updated = dict(row)
            updated.update(status="running", updated_at=now)
            return BatchJob(**updated)

    def create_pairing_code(self, ttl_minutes: int = 10) -> str:
        self.initialize()
        alphabet = string.ascii_uppercase + string.digits
        code = "".join(secrets.choice(alphabet) for _ in range(8))
        now = datetime.now(timezone.utc)
        expires = now + timedelta(minutes=max(1, min(ttl_minutes, 30)))
        digest = hashlib.sha256(code.encode("utf-8")).hexdigest()
        with _LOCK, self._connect() as connection:
            connection.execute("DELETE FROM pairing_codes WHERE expires_at < ? OR used_at IS NOT NULL", (now.isoformat(),))
            connection.execute(
                "INSERT INTO pairing_codes VALUES (?, ?, ?, NULL)",
                (digest, expires.isoformat(), now.isoformat()),
            )
        return code

    def exchange_pairing_code(self, code: str, device_name: str, days: int = 90) -> str | None:
        self.initialize()
        digest = hashlib.sha256(code.strip().upper().encode("utf-8")).hexdigest()
        now = datetime.now(timezone.utc)
        with _LOCK, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM pairing_codes WHERE code_hash=?", (digest,)
            ).fetchone()
            if row is None or row["used_at"] is not None or datetime.fromisoformat(row["expires_at"]) <= now:
                connection.rollback()
                return None
            token = secrets.token_urlsafe(32)
            token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
            connection.execute("UPDATE pairing_codes SET used_at=? WHERE code_hash=?", (now.isoformat(), digest))
            connection.execute(
                "INSERT INTO device_tokens VALUES (?, ?, ?, ?, NULL, NULL)",
                (token_hash, device_name, now.isoformat(), (now + timedelta(days=days)).isoformat()),
            )
            connection.commit()
        return token

    def authenticate_device(self, token: str) -> bool:
        self.initialize()
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now = datetime.now(timezone.utc)
        with _LOCK, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM device_tokens WHERE token_hash=?", (digest,)
            ).fetchone()
            if row is None or row["revoked_at"] is not None or datetime.fromisoformat(row["expires_at"]) <= now:
                return False
            connection.execute("UPDATE device_tokens SET last_used_at=? WHERE token_hash=?", (now.isoformat(), digest))
        return True


store = RoadModeStore()
