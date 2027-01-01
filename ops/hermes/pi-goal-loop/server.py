#!/usr/bin/env python3
"""Hermes MCP bridge for durable, steerable PI coding workers.

The MCP server is the Hermes supervisor's control surface. PI workers run as
independent RPC subprocesses; stdout is appended to disk and stdin is a named
pipe so a worker survives an MCP server restart and can still be steered.
"""

from __future__ import annotations

import json
import os
import signal
import sqlite3
import subprocess
import time
import uuid
import hashlib
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer


ROOT = Path(os.environ.get("PI_GOAL_LOOP_HOME", "~/.local/share/hermes-pi-goal-loop")).expanduser()
DB_PATH = ROOT / "workers.sqlite3"
PI_BIN = os.environ.get("PI_GOAL_LOOP_BIN", "pi")
PI_CONFIG = Path(os.environ.get("PI_CODING_AGENT_DIR", "~/.pi/agent")).expanduser()
PROVIDER = os.environ.get("PI_GOAL_LOOP_PROVIDER", "vulcan-qwen4")
MODEL = os.environ.get("PI_GOAL_LOOP_MODEL", "qwen4:35b-a3b-q4_K_M")
MAX_WORKERS = max(1, min(5, int(os.environ.get("PI_GOAL_LOOP_MAX_WORKERS", "3"))))
DEFAULT_TIMEOUT = max(60, min(8 * 60 * 60, int(os.environ.get("PI_GOAL_LOOP_TIMEOUT_SECONDS", "1800"))))
STALL_SECONDS = max(30, int(os.environ.get("PI_GOAL_LOOP_STALL_SECONDS", "120")))

mcp = MCPServer("hermes-pi-goal-loop")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect() -> sqlite3.Connection:
    ROOT.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS workers (
            id TEXT PRIMARY KEY,
            goal_id TEXT NOT NULL,
            original_goal TEXT NOT NULL,
            task TEXT NOT NULL,
            workspace TEXT NOT NULL,
            status TEXT NOT NULL,
            pid INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deadline REAL NOT NULL,
            fifo TEXT NOT NULL,
            log TEXT NOT NULL,
            session_dir TEXT NOT NULL,
            last_instruction TEXT NOT NULL DEFAULT ''
        )"""
    )
    return conn


@contextmanager
def _db():
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def _json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"


def _write_command(fifo: str, command: dict[str, Any]) -> None:
    """Open the persistent PI stdin FIFO and send one JSONL command."""
    try:
        fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
    except OSError as exc:
        raise RuntimeError(f"PI command channel is unavailable: {exc}") from exc
    try:
        payload = _json(command).encode("utf-8")
        if len(payload) > 60000:
            raise ValueError("PI instruction exceeds the 60 KB limit")
        os.write(fd, payload)
    finally:
        os.close(fd)


def _process_alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
        return True
    except (ProcessLookupError, PermissionError):
        return False


def _tail_report(log_path: Path) -> dict[str, Any]:
    """Summarize observable PI RPC events without exposing hidden reasoning."""
    if not log_path.exists():
        return {"events": [], "last_assistant_text": "", "turns_completed": 0}
    try:
        with log_path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - 2_000_000))
            lines = handle.read().decode("utf-8", errors="replace").splitlines()
    except OSError as exc:
        return {"events": [], "last_assistant_text": "", "turns_completed": 0, "read_error": str(exc)}
    events: list[dict[str, Any]] = []
    assistant_text = ""
    turns = 0
    for line in lines[-1200:]:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = event.get("type")
        if kind in {"agent_start", "agent_end", "turn_start", "turn_end", "tool_execution_start", "tool_execution_end", "auto_retry_start", "auto_retry_end"}:
            compact: dict[str, Any] = {"type": kind}
            for key in ("toolName", "isError", "attempt", "maxAttempts", "success"):
                if key in event:
                    compact[key] = event[key]
            if kind == "tool_execution_start" and isinstance(event.get("args"), dict):
                compact["tool"] = event.get("toolName")
                digest = hashlib.sha256(
                    json.dumps(event["args"], sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
                ).hexdigest()[:16]
                compact["call_fingerprint"] = f"{event.get('toolName')}:{digest}"
            events.append(compact)
        if kind == "turn_end":
            turns += 1
            message = event.get("message") or {}
            blocks = message.get("content") or []
            assistant_text = "\n".join(
                str(block.get("text", "")) for block in blocks
                if isinstance(block, dict) and block.get("type") == "text"
            )[-12000:]
    return {"events": events[-40:], "last_assistant_text": assistant_text, "turns_completed": turns}


def _repeated_call_warning(events: list[dict[str, Any]]) -> str:
    calls = [event.get("call_fingerprint") for event in events if event.get("type") == "tool_execution_start"]
    if len(calls) >= 3 and calls[-1] == calls[-2] == calls[-3]:
        return "The same tool call has been attempted three times consecutively. Redirect or stop the worker; do not repeat it."
    return ""


def _row(conn: sqlite3.Connection, worker_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM workers WHERE id=?", (worker_id,)).fetchone()
    if row is None:
        raise ValueError(f"Unknown PI worker id: {worker_id}")
    return row


@mcp.tool()
def pi_worker_preflight(workspace: str) -> dict[str, Any]:
    """Check PI, provider configuration, model availability, and workspace before spawning."""
    path = Path(workspace).expanduser().resolve()
    problems: list[str] = []
    if not path.is_dir():
        problems.append(f"Workspace does not exist or is not a directory: {path}")
    if not PI_CONFIG.is_dir():
        problems.append(f"PI config directory is unavailable: {PI_CONFIG}")
    models_file = PI_CONFIG / "models.json"
    if not models_file.is_file():
        problems.append(f"PI models.json is missing: {models_file}")
    try:
        result = subprocess.run([PI_BIN, "--version"], capture_output=True, text=True, timeout=5, check=False)
        if result.returncode:
            problems.append((result.stderr or result.stdout).strip()[:500] or "PI version check failed")
        pi_version = (result.stdout or result.stderr).strip()[:120]
    except (OSError, subprocess.TimeoutExpired) as exc:
        pi_version = "unavailable"
        problems.append(f"Cannot run PI ({PI_BIN}): {exc}")
    try:
        with models_file.open(encoding="utf-8") as handle:
            config = json.load(handle)
        provider_config = config.get("providers", {}).get(PROVIDER, {})
        models = provider_config.get("models", [])
        model_ids = [item.get("id") for item in models if isinstance(item, dict)]
        if MODEL not in model_ids:
            problems.append(f"Model {MODEL!r} is not configured under provider {PROVIDER!r}")
        elif provider_config.get("baseUrl"):
            request = urllib.request.Request(
                provider_config["baseUrl"].rstrip("/") + "/models",
                headers={"Authorization": f"Bearer {provider_config.get('apiKey', 'ollama')}"},
            )
            try:
                with urllib.request.urlopen(request, timeout=5) as response:
                    catalog = json.loads(response.read(1_000_000).decode("utf-8"))
                live_ids = [entry.get("id") for entry in catalog.get("data", []) if isinstance(entry, dict)]
                if MODEL not in live_ids:
                    problems.append(f"Configured provider endpoint does not list model {MODEL!r}")
            except (OSError, ValueError, urllib.error.URLError) as exc:
                problems.append(f"Provider endpoint did not answer its model-list check: {type(exc).__name__}")
    except (OSError, json.JSONDecodeError) as exc:
        model_ids = []
        problems.append(f"Cannot read valid PI model configuration: {exc}")
    return {
        "ready": not problems,
        "problems": problems,
        "pi_version": pi_version,
        "provider": PROVIDER,
        "model": MODEL,
        "configured_model_ids": model_ids,
        "workspace": str(path),
        "instruction": "Do not spawn a worker until every preflight problem is resolved.",
    }


@mcp.tool()
def pi_worker_spawn(
    original_goal: str,
    task: str,
    workspace: str,
    goal_id: str = "",
    timeout_seconds: int = 0,
) -> dict[str, Any]:
    """Start a PI coding subagent for one bounded task under the original goal.

    Hermes should first run pi_worker_preflight. Keep concurrent workers in
    separate workspaces. The original goal is persisted and included in every
    worker's prompt so reports can be judged against the user's goal.
    """
    original_goal = original_goal.strip()
    task = task.strip()
    if not original_goal or not task:
        raise ValueError("original_goal and task are required")
    workspace_path = Path(workspace).expanduser().resolve()
    if not workspace_path.is_dir():
        raise ValueError(f"Workspace is not a directory: {workspace_path}")
    preflight = pi_worker_preflight(str(workspace_path))
    if not preflight["ready"]:
        return {"started": False, "blocked": True, **preflight}
    deadline_seconds = timeout_seconds or DEFAULT_TIMEOUT
    deadline_seconds = max(60, min(8 * 60 * 60, int(deadline_seconds)))
    with _db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        active = conn.execute("SELECT id,workspace,pid FROM workers WHERE status='running'").fetchall()
        for item in active:
            if not _process_alive(item["pid"]):
                conn.execute("UPDATE workers SET status='finished',updated_at=? WHERE id=?", (_now(), item["id"]))
        active = conn.execute("SELECT id,workspace FROM workers WHERE status='running'").fetchall()
        if len(active) >= MAX_WORKERS:
            return {"started": False, "blocked": True, "reason": f"Worker cap reached ({MAX_WORKERS})", "active_workers": [dict(row) for row in active]}
        same_workspace = [row["id"] for row in active if row["workspace"] == str(workspace_path)]
        if same_workspace:
            return {"started": False, "blocked": True, "reason": "A worker is already running in this workspace; use separate worktrees to avoid file collisions", "worker_ids": same_workspace}

        worker_id = f"pi-{uuid.uuid4().hex[:12]}"
        resolved_goal_id = goal_id.strip() or f"goal-{uuid.uuid4().hex[:10]}"
        worker_dir = ROOT / "workers" / worker_id
        worker_dir.mkdir(parents=True, exist_ok=False)
        fifo_path = worker_dir / "stdin.fifo"
        os.mkfifo(fifo_path, 0o600)
        log_path = worker_dir / "events.jsonl"
        session_dir = worker_dir / "sessions"
        session_dir.mkdir()
        prompt = (
            "You are a PI coding subagent supervised by Hermes.\n"
            f"ORIGINAL USER GOAL (preserve this as the final success criterion):\n{original_goal}\n\n"
            f"YOUR ASSIGNED TASK:\n{task}\n\n"
            f"WORKSPACE: {workspace_path}\n\n"
            "Rules: inspect the repository and its instructions before editing; make concrete code changes; "
            "do not claim completion without evidence; run relevant checks when requested by the task; "
            "report files changed, commands/checks and results, remaining gaps, and any blocker. "
            "If the assigned task conflicts with the original goal, explain the conflict and ask the supervisor."
        )
        env = os.environ.copy()
        env["PI_CODING_AGENT_DIR"] = str(PI_CONFIG)
        env["PI_OFFLINE"] = env.get("PI_OFFLINE", "1")
        fifo_fd = os.open(fifo_path, os.O_RDWR | os.O_NONBLOCK)
        log_handle = log_path.open("ab", buffering=0)
        command = [
            PI_BIN, "--mode", "rpc", "--provider", PROVIDER, "--model", MODEL,
            "--session-dir", str(session_dir), "--name", f"{resolved_goal_id}-{worker_id}",
            "--tools", "read,bash,edit,write,grep,find,ls", "--approve",
        ]
        try:
            process = subprocess.Popen(
                command, cwd=workspace_path, env=env, stdin=fifo_fd,
                stdout=log_handle, stderr=subprocess.STDOUT,
                start_new_session=True, close_fds=True,
            )
        except BaseException:
            os.close(fifo_fd)
            log_handle.close()
            raise
        os.close(fifo_fd)
        conn.execute(
            "INSERT INTO workers(id,goal_id,original_goal,task,workspace,status,pid,created_at,updated_at,deadline,fifo,log,session_dir,last_instruction) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (worker_id, resolved_goal_id, original_goal, task, str(workspace_path), "running", process.pid, _now(), _now(), time.time() + deadline_seconds, str(fifo_path), str(log_path), str(session_dir), prompt),
        )
        conn.commit()
    try:
        _write_command(str(fifo_path), {"type": "prompt", "message": prompt})
    except Exception as exc:
        with _db() as conn:
            conn.execute("UPDATE workers SET status='blocked',updated_at=? WHERE id=?", (_now(), worker_id))
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        return {"started": False, "blocked": True, "worker_id": worker_id, "reason": f"PI started but initial prompt delivery failed: {exc}"}
    return {
        "started": True,
        "worker_id": worker_id,
        "goal_id": resolved_goal_id,
        "pid": process.pid,
        "provider": PROVIDER,
        "model": MODEL,
        "workspace": str(workspace_path),
        "deadline_seconds": deadline_seconds,
        "instruction": "Poll pi_worker_status. Compare every report to original_goal; use pi_worker_steer to correct direction or pi_worker_stop to halt.",
    }


@mcp.tool()
def pi_worker_status(worker_id: str) -> dict[str, Any]:
    """Inspect PI worker state, recent tool activity, and its latest report."""
    with _db() as conn:
        row = _row(conn, worker_id)
        report = _tail_report(Path(row["log"]))
        alive = _process_alive(row["pid"])
        status = row["status"]
        updated_at = row["updated_at"]
        log_path = Path(row["log"])
        lifecycle = [event["type"] for event in report["events"] if event["type"] in {"agent_start", "agent_end"}]
        worker_is_waiting_for_supervisor = bool(lifecycle and lifecycle[-1] == "agent_end")
        if status == "running":
            if not alive:
                status = "finished"
                conn.execute("UPDATE workers SET status=?,updated_at=? WHERE id=?", (status, _now(), worker_id))
            elif time.time() >= row["deadline"]:
                status = "timed_out"
            elif not worker_is_waiting_for_supervisor and log_path.exists() and time.time() - log_path.stat().st_mtime > STALL_SECONDS:
                status = "stalled"
            elif log_path.exists():
                updated_at = datetime.fromtimestamp(log_path.stat().st_mtime, timezone.utc).isoformat()
        if status == "running" and alive and worker_is_waiting_for_supervisor:
            status = "awaiting_supervisor"
        repeated_call_warning = _repeated_call_warning(report["events"])
        if status == "timed_out" and alive:
            try:
                os.killpg(row["pid"], signal.SIGTERM)
            except ProcessLookupError:
                pass
            conn.execute("UPDATE workers SET status='timed_out',updated_at=? WHERE id=?", (_now(), worker_id))
        return {
            "worker_id": worker_id,
            "goal_id": row["goal_id"],
            "original_goal": row["original_goal"],
            "assigned_task": row["task"],
            "workspace": row["workspace"],
            "status": status,
            "pid": row["pid"],
            "alive": alive,
            "last_activity_at": updated_at,
            "deadline_at_epoch": row["deadline"],
            "turns_completed": report["turns_completed"],
            "recent_events": report["events"],
            "last_report": report["last_assistant_text"],
            "repeated_call_warning": repeated_call_warning,
            "log_path": row["log"],
            "supervisor_action": "Judge progress against original_goal. If stalled, repeating, or off task, steer or stop; do not silently retry the same failing action.",
        }


@mcp.tool()
def pi_worker_steer(worker_id: str, guidance: str) -> dict[str, Any]:
    """Redirect a running PI worker with Hermes feedback tied to the original goal."""
    guidance = guidance.strip()
    if not guidance:
        raise ValueError("guidance is required")
    with _db() as conn:
        row = _row(conn, worker_id)
        if row["status"] != "running" or not _process_alive(row["pid"]):
            return {"steered": False, "reason": "Worker is not running", "status": row["status"]}
        message = (
            "SUPERVISOR REDIRECTION. Keep the original user goal as the final criterion.\n"
            f"Original goal: {row['original_goal']}\n"
            f"Assigned task: {row['task']}\n"
            f"Hermes feedback: {guidance}\n"
            "Acknowledge this direction, stop pursuing any conflicting approach, and report concrete progress or the precise blocker."
        )
        report = _tail_report(Path(row["log"]))
        lifecycle = [event["type"] for event in report["events"] if event["type"] in {"agent_start", "agent_end"}]
        command_type = "steer" if lifecycle and lifecycle[-1] == "agent_start" else "prompt"
        command = {"type": command_type, "message": message}
        if command_type == "prompt":
            command["streamingBehavior"] = "steer"
        _write_command(row["fifo"], command)
        conn.execute("UPDATE workers SET updated_at=?,last_instruction=? WHERE id=?", (_now(), message, worker_id))
        return {"steered": True, "worker_id": worker_id, "delivery": command_type, "guidance": guidance, "original_goal": row["original_goal"]}


@mcp.tool()
def pi_worker_stop(worker_id: str, reason: str = "Stopped by Hermes supervisor") -> dict[str, Any]:
    """Stop a PI worker that is looping, blocked, unsafe, or no longer useful."""
    with _db() as conn:
        row = _row(conn, worker_id)
        if not _process_alive(row["pid"]):
            conn.execute("UPDATE workers SET status='stopped',updated_at=? WHERE id=?", (_now(), worker_id))
            return {"stopped": True, "worker_id": worker_id, "was_running": False, "reason": reason}
        try:
            _write_command(row["fifo"], {"type": "abort"})
        except RuntimeError:
            pass
        try:
            os.killpg(row["pid"], signal.SIGTERM)
        except ProcessLookupError:
            pass
        conn.execute("UPDATE workers SET status='stopped',updated_at=? WHERE id=?", (_now(), worker_id))
        return {"stopped": True, "worker_id": worker_id, "was_running": True, "reason": reason}


@mcp.tool()
def pi_worker_list(goal_id: str = "") -> dict[str, Any]:
    """List PI workers so Hermes can monitor all delegated tasks under a goal."""
    with _db() as conn:
        if goal_id.strip():
            rows = conn.execute("SELECT * FROM workers WHERE goal_id=? ORDER BY created_at", (goal_id.strip(),)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM workers ORDER BY created_at DESC LIMIT 50").fetchall()
    result = []
    for row in rows:
        snapshot = pi_worker_status(row["id"])
        result.append({"worker_id": row["id"], "goal_id": row["goal_id"], "task": row["task"], "workspace": row["workspace"], "status": snapshot["status"], "alive": snapshot["alive"], "pid": row["pid"]})
    return {"workers": result, "worker_cap": MAX_WORKERS}


if __name__ == "__main__":
    mcp.run(transport="stdio")
