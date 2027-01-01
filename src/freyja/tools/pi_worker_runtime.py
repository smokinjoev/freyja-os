from __future__ import annotations

import json
import fcntl
import os
import re
import signal
import subprocess
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from freyja.config import settings


PI_BIN = os.environ.get("FREYJA_PI_BIN", "/opt/homebrew/bin/pi")
MODEL_ID = "qwen4:35b-a3b-q4_K_M"
PROVIDER_ID = "freyja-vulcan"
MODEL_URL = "http://100.94.80.21:11437/v1"
MAX_TASK_SECONDS = 1200
MAX_GOAL_SECONDS = 4 * 60 * 60
MAX_ITERATIONS = 12
MAX_PROMPT_CHARS = 30000
MAX_LOG_CHARS = 12000
_JOB_ID = re.compile(r"^pi-[a-f0-9]{12}$")
_PROCESS_HANDLES: dict[str, subprocess.Popen[bytes]] = {}


def _state_root() -> Path:
    return Path.home() / ".local" / "state" / "freyja" / "pi-workers"


def _config_root() -> Path:
    return Path.home() / ".local" / "state" / "freyja" / "pi-agent-config"


def _ensure_pi_config() -> Path:
    root = _config_root()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    root.chmod(0o700)
    config = {
        "providers": {
            PROVIDER_ID: {
                "baseUrl": MODEL_URL,
                "api": "openai-completions",
                "apiKey": "ollama",
                "compat": {"supportsDeveloperRole": False, "supportsReasoningEffort": False},
                "models": [{"id": MODEL_ID, "name": "Vulcan Qwen4 (resident)", "contextWindow": 65536, "maxTokens": 8192}],
            }
        }
    }
    path = root / "models.json"
    expected = json.dumps(config, indent=2) + "\n"
    if not path.exists() or path.read_text(encoding="utf-8") != expected:
        temp = path.with_suffix(".json.tmp")
        temp.write_text(expected, encoding="utf-8")
        temp.chmod(0o600)
        temp.replace(path)
    return root


def _job_path(job_id: str) -> Path:
    if not _JOB_ID.fullmatch(job_id):
        raise ValueError("Invalid Pi worker ID.")
    return _state_root() / job_id / "state.json"


def _read_job(job_id: str) -> tuple[dict[str, Any], Path]:
    path = _job_path(job_id)
    if not path.is_file():
        raise FileNotFoundError(f"Pi worker not found: {job_id}")
    return json.loads(path.read_text(encoding="utf-8")), path


def _save_job(path: Path, job: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    temp.write_text(json.dumps(job, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temp.chmod(0o600)
    temp.replace(path)


def _validate_directory(value: str) -> Path:
    root = Path(settings.repository_root).expanduser().resolve()
    candidate = Path(value or root).expanduser().resolve()
    if not candidate.is_dir():
        raise ValueError(f"Project folder does not exist: {candidate}")
    if candidate != root and root not in candidate.parents:
        raise ValueError(f"Pi workers are limited to the configured repository: {root}")
    return candidate


def _process_is_pi(pid: int, session_dir: Path) -> bool:
    try:
        result = subprocess.run(["ps", "-p", str(pid), "-o", "comm=,stat="], capture_output=True, text=True, timeout=3)
        process_group = os.getpgid(pid)
    except (OSError, subprocess.TimeoutExpired):
        return False
    # Pi's packaged CLI sets its process title to the bare name "pi" on macOS;
    # its argv (including --session-dir) is hidden by `ps`. We launch each job
    # in its own process group, so require that group identity as well.
    fields = result.stdout.split()
    return result.returncode == 0 and len(fields) >= 2 and fields[0].lower() == "pi" and not fields[-1].startswith("Z") and process_group == pid


def _start_process(job: dict[str, Any], path: Path, prompt: str, *, continue_session: bool) -> dict[str, Any]:
    config_dir = _ensure_pi_config()
    session_dir = Path(job["session_dir"])
    session_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    log_path = Path(job["log_path"])
    log_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    args = [PI_BIN, "--provider", PROVIDER_ID, "--model", MODEL_ID, "--print", "--approve", "--tools", "read,write,edit,bash", "--session-dir", str(session_dir)]
    if continue_session:
        args.append("--continue")
    args.append(prompt)
    env = os.environ.copy()
    env["PI_CODING_AGENT_DIR"] = str(config_dir)
    with log_path.open("ab") as output:
        process = subprocess.Popen(
            args,
            cwd=job["directory"],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    log_path.chmod(0o600)
    _PROCESS_HANDLES[job["job_id"]] = process
    now = time.time()
    job.update({"pid": process.pid, "started_at": now, "deadline": now + MAX_TASK_SECONDS, "state": "running", "exit_code": None})
    _save_job(path, job)
    return {"ok": True, "job_id": job["job_id"], "state": "running", "iteration": job["iteration"], "pid": process.pid, "model": MODEL_ID, "directory": job["directory"], "deadline_seconds": MAX_TASK_SECONDS}


def _tail_log(job: dict[str, Any]) -> str:
    path = Path(job["log_path"])
    if not path.is_file():
        return ""
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - MAX_LOG_CHARS * 4))
        return stream.read().decode("utf-8", errors="replace")[-MAX_LOG_CHARS:]


def _session_activity(job: dict[str, Any]) -> dict[str, str] | None:
    files = sorted(Path(job["session_dir"]).glob("*.jsonl"), key=lambda item: item.stat().st_mtime, reverse=True)
    if not files:
        return None
    try:
        with files[0].open("rb") as stream:
            stream.seek(max(0, files[0].stat().st_size - 2_000_000))
            lines = stream.read().decode("utf-8", errors="replace").splitlines()[-2000:]
    except OSError:
        return None
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        message = entry.get("message") or {}
        role = message.get("role")
        content = message.get("content") or []
        if role == "assistant":
            calls = [item for item in content if isinstance(item, dict) and item.get("type") == "toolCall"]
            if calls:
                return {"type": "tool_call", "tool": str(calls[-1].get("name") or "tool")}
            text = "\n".join(str(item.get("text") or "") for item in content if isinstance(item, dict) and item.get("type") == "text").strip()
            if text:
                return {"type": "worker_report", "text": text[-2000:]}
        if role == "toolResult":
            text = "\n".join(str(item.get("text") or "") for item in content if isinstance(item, dict) and item.get("type") == "text").strip()
            if text:
                return {"type": "tool_result", "text": text[-800:]}
    return None


def _has_active_worker() -> str | None:
    root = _state_root()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    root.chmod(0o700)
    if not root.is_dir():
        return None
    for state_path in root.glob("pi-*/state.json"):
        try:
            job = json.loads(state_path.read_text(encoding="utf-8"))
            if job.get("state") != "running":
                continue
            pid = int(job.get("pid") or 0)
            session_dir = Path(job.get("session_dir") or "")
            process = _PROCESS_HANDLES.get(str(job.get("job_id") or ""))
            if (process is not None and process.poll() is None) or _process_is_pi(pid, session_dir):
                return str(job.get("job_id") or "unknown")
            job.update({"state": "interrupted", "finished_at": time.time()})
            _save_job(state_path, job)
        except (OSError, ValueError, json.JSONDecodeError):
            continue
    return None


@contextmanager
def _worker_lock():
    root = _state_root()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    root.chmod(0o700)
    fd = os.open(root / ".worker.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _with_worker_lock(action, arguments: dict[str, Any]) -> dict[str, Any]:
    try:
        with _worker_lock():
            return action(arguments)
    except BlockingIOError:
        return {"ok": False, "state": "busy", "error": "Another Pi worker operation is in progress. Retry shortly."}


def pi_worker_start(arguments: dict[str, Any]) -> dict[str, Any]:
    return _with_worker_lock(_pi_worker_start_locked, arguments)


def _pi_worker_start_locked(arguments: dict[str, Any]) -> dict[str, Any]:
    goal = str(arguments.get("goal") or "").strip()
    task = str(arguments.get("task") or "").strip()
    if not goal or not task:
        return {"ok": False, "error": "pi.start requires both the original goal and this worker's bounded task."}
    if len(goal) + len(task) > MAX_PROMPT_CHARS:
        return {"ok": False, "error": f"Goal and task must total at most {MAX_PROMPT_CHARS} characters."}
    active_job = _has_active_worker()
    if active_job:
        return {"ok": False, "state": "busy", "active_job_id": active_job, "error": "One Qwen4 Pi worker is already running. Check or stop that worker before starting another."}
    try:
        directory = _validate_directory(str(arguments.get("directory") or settings.repository_root))
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    job_id = "pi-" + uuid.uuid4().hex[:12]
    home = _state_root() / job_id
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    home.chmod(0o700)
    job = {
        "job_id": job_id,
        "goal": goal,
        "task": task,
        "directory": str(directory),
        "session_dir": str(home / "session"),
        "log_path": str(home / "worker.log"),
        "iteration": 1,
        "created_at": time.time(),
        "state": "queued",
    }
    prompt = (
        "You are a coding worker supervised by Smith. The user's original goal is:\n"
        f"{goal}\n\nYour assignment for this iteration is:\n{task}\n\n"
        "Work only in the current project folder. Inspect relevant files, make the requested changes, "
        "run focused checks when practical, and report files changed, checks run, results, and blockers. "
        "Do not claim completion unless the assignment is actually complete."
    )
    return _start_process(job, _job_path(job_id), prompt, continue_session=False)


def pi_worker_status(arguments: dict[str, Any]) -> dict[str, Any]:
    return _with_worker_lock(_pi_worker_status_locked, arguments)


def _pi_worker_status_locked(arguments: dict[str, Any]) -> dict[str, Any]:
    job_id = str(arguments.get("job_id") or "").strip()
    try:
        job, path = _read_job(job_id)
    except (ValueError, FileNotFoundError, json.JSONDecodeError) as exc:
        return {"ok": False, "error": str(exc)}
    if job.get("state") in {"running", "interrupted"}:
        pid = int(job.get("pid") or 0)
        process = _PROCESS_HANDLES.get(job_id)
        process_running = (process is not None and process.poll() is None) or _process_is_pi(pid, Path(job["session_dir"]))
        if process is not None and process.poll() is not None:
            exit_code = process.returncode
            job.update({"state": "completed" if exit_code == 0 else "failed", "exit_code": exit_code, "finished_at": time.time()})
            _save_job(path, job)
            _PROCESS_HANDLES.pop(job_id, None)
        elif process_running:
            if time.time() > float(job.get("deadline") or 0):
                try:
                    os.killpg(pid, signal.SIGTERM)
                except OSError:
                    pass
                if process is not None:
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        try:
                            os.killpg(pid, signal.SIGKILL)
                        except OSError:
                            pass
                else:
                    for _ in range(20):
                        if not _process_is_pi(pid, Path(job["session_dir"])):
                            break
                        time.sleep(0.1)
                    else:
                        try:
                            os.killpg(pid, signal.SIGKILL)
                        except OSError:
                            pass
                job.update({"state": "timed_out", "finished_at": time.time()})
                _save_job(path, job)
                _PROCESS_HANDLES.pop(job_id, None)
            elif job.get("state") != "running":
                job.update({"state": "running"})
                _save_job(path, job)
        elif job.get("state") in {"running", "interrupted"}:
            activity = _session_activity(job)
            if activity and activity.get("type") == "worker_report":
                state = "completed"
            elif time.time() > float(job.get("deadline") or 0):
                state = "timed_out"
            else:
                state = "interrupted"
            if job.get("state") != state:
                job.update({"state": state, "finished_at": time.time()})
                _save_job(path, job)
    now = time.time()
    log_path = Path(job["log_path"])
    last_output = log_path.stat().st_mtime if log_path.exists() else None
    session_files = list(Path(job["session_dir"]).glob("*.jsonl"))
    if session_files:
        session_update = max(item.stat().st_mtime for item in session_files)
        last_output = max(last_output or session_update, session_update)
    return {
        "ok": True,
        "job_id": job_id,
        "state": job["state"],
        "iteration": job["iteration"],
        "elapsed_seconds": max(0, int(now - float(job.get("started_at") or now))),
        "deadline_in_seconds": max(0, int(float(job.get("deadline") or now) - now)) if job.get("state") == "running" else 0,
        "quiet_seconds": max(0, int(now - last_output)) if last_output else None,
        "directory": job["directory"],
        "model": MODEL_ID,
        "recent_activity": _session_activity(job),
        "log_tail": _tail_log(job),
    }


def pi_worker_feedback(arguments: dict[str, Any]) -> dict[str, Any]:
    return _with_worker_lock(_pi_worker_feedback_locked, arguments)


def _pi_worker_feedback_locked(arguments: dict[str, Any]) -> dict[str, Any]:
    job_id = str(arguments.get("job_id") or "").strip()
    feedback = str(arguments.get("feedback") or "").strip()
    if not feedback:
        return {"ok": False, "error": "pi.feedback requires specific supervisor feedback and the next instruction."}
    if len(feedback) > MAX_PROMPT_CHARS:
        return {"ok": False, "error": f"Feedback must be at most {MAX_PROMPT_CHARS} characters."}
    try:
        job, path = _read_job(job_id)
    except (ValueError, FileNotFoundError, json.JSONDecodeError) as exc:
        return {"ok": False, "error": str(exc)}
    status = _pi_worker_status_locked({"job_id": job_id})
    if status.get("state") == "running":
        return {"ok": False, "job_id": job_id, "state": "running", "error": "Wait for this worker iteration to finish before sending the next direction."}
    if not status.get("ok"):
        return status
    job, path = _read_job(job_id)
    if job.get("state") not in {"completed", "interrupted"}:
        return {"ok": False, "job_id": job_id, "state": job.get("state"), "error": "This worker was stopped; start a new worker for another attempt."}
    active_job = _has_active_worker()
    if active_job:
        return {"ok": False, "state": "busy", "active_job_id": active_job, "error": "One Qwen4 Pi worker is already running. Check or stop it before continuing another worker."}
    if int(job.get("iteration", 1)) >= MAX_ITERATIONS:
        return {"ok": False, "job_id": job_id, "state": job["state"], "error": f"This goal reached the {MAX_ITERATIONS}-iteration limit; report progress and open a new goal if needed."}
    if time.time() - float(job.get("created_at") or time.time()) >= MAX_GOAL_SECONDS:
        return {"ok": False, "job_id": job_id, "state": job["state"], "error": "This goal reached its four-hour limit; report progress and open a new goal if needed."}
    job["iteration"] = int(job.get("iteration", 1)) + 1
    job["last_feedback"] = feedback
    prompt = (
        f"Original user goal (keep this as the acceptance target):\n{job['goal']}\n\n"
        f"Supervisor review and next direction:\n{feedback}\n\n"
        "Continue in the same project folder and session. Make only the changes needed for this direction, "
        "run focused checks when practical, and report files changed, checks and results, remaining goal gaps, or blockers."
    )
    return _start_process(job, path, prompt, continue_session=True)


def pi_worker_stop(arguments: dict[str, Any]) -> dict[str, Any]:
    return _with_worker_lock(_pi_worker_stop_locked, arguments)


def _pi_worker_stop_locked(arguments: dict[str, Any]) -> dict[str, Any]:
    job_id = str(arguments.get("job_id") or "").strip()
    try:
        job, path = _read_job(job_id)
    except (ValueError, FileNotFoundError, json.JSONDecodeError) as exc:
        return {"ok": False, "error": str(exc)}
    pid = int(job.get("pid") or 0)
    process = _PROCESS_HANDLES.get(job_id)
    is_running = process is not None and process.poll() is None
    if job.get("state") not in {"running", "interrupted"} or not (is_running or _process_is_pi(pid, Path(job["session_dir"]))):
        if process is not None and process.poll() is not None:
            _PROCESS_HANDLES.pop(job_id, None)
        return {"ok": True, "job_id": job_id, "state": job.get("state"), "already_finished": True, "recent_activity": _session_activity(job)}
    if is_running or _process_is_pi(pid, Path(job["session_dir"])):
        try:
            os.killpg(pid, signal.SIGTERM)
        except OSError as exc:
            return {"ok": False, "job_id": job_id, "error": str(exc)}
        if process is not None:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(pid, signal.SIGKILL)
                    process.wait(timeout=2)
                except (OSError, subprocess.TimeoutExpired):
                    pass
        else:
            for _ in range(20):
                if not _process_is_pi(pid, Path(job["session_dir"])):
                    break
                time.sleep(0.1)
            else:
                try:
                    os.killpg(pid, signal.SIGKILL)
                except OSError:
                    pass
    job.update({"state": "stopped", "finished_at": time.time()})
    _save_job(path, job)
    _PROCESS_HANDLES.pop(job_id, None)
    return {"ok": True, "job_id": job_id, "state": "stopped", "log_tail": _tail_log(job)}
