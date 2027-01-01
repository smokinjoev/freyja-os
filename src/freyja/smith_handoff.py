"""Durable handoff to the single Atlas Hermes Smith profile."""
import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path


def root():
    p = Path.home() / ".local/state/freyja/smith-handoffs"
    p.mkdir(parents=True, exist_ok=True, mode=0o700)
    return p


def save(p, data):
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.chmod(0o600)
    tmp.replace(p)


def submit(args):
    goal = str(args.get("goal") or "").strip()
    if not goal or len(goal) > 12000:
        return {"ok": False, "error": "Provide a goal of 1–12000 characters."}
    job = "smith-" + uuid.uuid4().hex[:12]
    p = root() / (job + ".json")
    save(p, {"job_id": job, "state": "queued", "goal": goal, "created_at": time.time()})
    subprocess.Popen([sys.executable, "-m", "freyja.smith_handoff", job],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    return {"ok": True, "job_id": job, "state": "queued"}


def status(args):
    job = str(args.get("job_id") or "")
    if not re.fullmatch(r"smith-[a-f0-9]{12}", job):
        return {"ok": False, "error": "Invalid Smith handoff ID."}
    try:
        data = json.loads((root() / (job + ".json")).read_text())
    except (OSError, ValueError):
        return {"ok": False, "error": "Handoff not found."}
    return {"ok": True, **{k: data.get(k) for k in
            ("job_id", "state", "created_at", "finished_at", "result", "exit_code")}}


def run(job):
    if not re.fullmatch(r"smith-[a-f0-9]{12}", job):
        return
    p = root() / (job + ".json")
    data = json.loads(p.read_text())
    data["state"] = "running"
    save(p, data)
    prompt = ("You are Hermes Smith, the sole coding supervisor. Handle this "
              "authorized request using the existing Pi coding tools. Preserve "
              "the goal, respect approvals, inspect actual changes and report "
              "evidence or blockers. Do not use the retired Cloyd-Smith queue.\n"
              + data["goal"])
    try:
        r = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
             "joe@100.119.235.114",
             "/home/joe/.local/bin/smith chat --oneshot --quiet --max-turns 30 --run-budget 1800 --query-file -"],
            input=prompt, text=True, capture_output=True, timeout=1900)
        data.update(state="completed" if r.returncode == 0 else "failed",
                    exit_code=r.returncode, result=(r.stdout if r.returncode == 0 else r.stderr)[-12000:])
    except (OSError, subprocess.TimeoutExpired) as exc:
        data.update(state="failed", result=type(exc).__name__)
    data["finished_at"] = time.time()
    save(p, data)


if __name__ == "__main__":
    run(sys.argv[1])
