#!/usr/bin/env python3
"""Limit allowlisted desktop CPU hogs, never model runners or GPU devices."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import time
import urllib.request
from pathlib import Path

IDLE_SECONDS = 300
HOT_SECONDS = 120
INTERVAL = 30
STATE = Path.home() / ".local/state/freyja/vulcan-idle-watchdog.json"
PROC = Path("/proc")


def get_json(url):
    with urllib.request.urlopen(url, timeout=3) as response:
        return json.load(response)


def read_process(path):
    stat = (path / "stat").read_text().rsplit(")", 1)[1].split()
    return {
        "pid": int(path.name),
        "start": int(stat[19]),
        "ticks": int(stat[11]) + int(stat[12]),
        "argv": (path / "cmdline").read_bytes().decode().rstrip("\0").split("\0"),
    }


def processes():
    result = []
    for path in PROC.glob("[0-9]*"):
        try:
            result.append(read_process(path))
        except (OSError, ValueError, IndexError, UnicodeError):
            continue
    return result


def model_activity(procs):
    """Fail closed when discovery, health, or any runner slot is uncertain."""
    try:
        loaded = 0
        for port in (11434, 11436):
            models = get_json(f"http://127.0.0.1:{port}/api/ps")["models"]
            if not isinstance(models, list):
                raise ValueError("invalid model list")
            loaded += len(models)
        runners = [p for p in procs if p["argv"][0] == "/usr/local/lib/ollama/llama-server"]
        if len(runners) != loaded:
            return "unknown", "runner/model count mismatch"
        for runner in runners:
            argv = runner["argv"]
            port = int(argv[argv.index("--port") + 1])
            slots = get_json(f"http://127.0.0.1:{port}/slots")
            if not isinstance(slots, list) or not slots:
                raise ValueError("missing slots")
            for slot in slots:
                if not isinstance(slot, dict):
                    raise ValueError("invalid slot")
                if slot.get("is_processing") is True:
                    return "busy", "model is processing"
                if slot.get("is_processing") is not False:
                    raise ValueError("unknown slot state")
        return "idle", "all model slots idle"
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        return "unknown", f"model probe failed: {type(exc).__name__}"


def desktop_target(proc):
    """Require exact executable, owner and dedicated user cgroup."""
    path = PROC / str(proc["pid"])
    try:
        if path.stat().st_uid != os.getuid():
            return None
        exe = str((path / "exe").resolve(strict=True))
        groups = (path / "cgroup").read_text().splitlines()
        group = next(line[3:] for line in groups if line.startswith("0::"))
        prefix = f"/user.slice/user-{os.getuid()}.slice/user@{os.getuid()}.service/app.slice/"
        if not group.startswith(prefix):
            return None
        unit = group[len(prefix):]
        if exe == "/usr/bin/gnome-keyring-daemon" and unit == "gnome-keyring-daemon.service":
            return {"unit": unit, "group": group, "threshold": 60, "quota": 20}
        if re.fullmatch(r"/snap/snap-store/[0-9]+/bin/snap-store", exe) and re.fullmatch(
            r"snap\.snap-store\.[a-zA-Z0-9_-]+\.scope", unit
        ):
            return {"unit": unit, "group": group, "threshold": 15, "quota": 10}
    except (OSError, StopIteration):
        pass
    return None


def sensors():
    values = {}
    for path in Path("/sys/class/hwmon").glob("hwmon*"):
        try:
            name = (path / "name").read_text().strip()
            if name in ("amdgpu", "k10temp"):
                values[name + "_c"] = int((path / "temp1_input").read_text()) / 1000
            if name == "amdgpu":
                values["gpu_w"] = int((path / "power1_average").read_text()) / 1_000_000
        except (OSError, ValueError):
            continue
    for path in Path("/sys/class/drm").glob("card*/device/gpu_busy_percent"):
        try:
            values["gpu_busy_percent"] = int(path.read_text())
        except (OSError, ValueError):
            continue
    return values


def limit_cpu(proc, target):
    # Recheck identity and activity immediately before applying a runtime-only cap.
    current = read_process(PROC / str(proc["pid"]))
    if current["start"] != proc["start"] or desktop_target(current) != target:
        return "skipped: process changed"
    if model_activity(processes())[0] != "idle":
        return "skipped: model activity changed"
    group = Path("/sys/fs/cgroup") / target["group"].lstrip("/")
    maximum, period = (group / "cpu.max").read_text().split()
    if maximum != "max" and int(maximum) / int(period) * 100 <= target["quota"]:
        return "already limited"
    subprocess.run(
        ["systemctl", "--user", "set-property", "--runtime", target["unit"],
         f"CPUQuota={target['quota']}%"],
        check=True, capture_output=True, text=True, timeout=10,
    )
    maximum, period = (group / "cpu.max").read_text().split()
    if maximum == "max" or int(maximum) / int(period) * 100 > target["quota"] + 0.1:
        raise RuntimeError("CPU quota verification failed")
    return "limited"


class Watchdog:
    def __init__(self):
        # Always re-establish the idle window after restart; never trust old samples.
        self.idle_since = None
        self.samples = {}
        self.hot_since = {}
        self.gpu_since = None
        self.last_event = None

    def sample(self, now, activity, candidates, telemetry, apply=False):
        if activity == "idle":
            if self.idle_since is None:
                self.idle_since = now
        else:
            self.idle_since = None
            self.hot_since.clear()
        idle_for = 0 if self.idle_since is None else now - self.idle_since
        report = {"time": time.time(), "activity": activity, "idle_seconds": idle_for,
                  "sensors": telemetry, "processes": [], "actions": [], "apply": apply}
        seen = set()
        for proc, target in candidates:
            key = (proc["pid"], proc["start"])
            seen.add(key)
            previous = self.samples.get(key)
            self.samples[key] = (now, proc["ticks"])
            if previous is None or now <= previous[0]:
                continue
            cpu = max(0, (proc["ticks"] - previous[1]) / os.sysconf("SC_CLK_TCK") /
                      (now - previous[0]) * 100)
            report["processes"].append({"pid": proc["pid"], "unit": target["unit"], "cpu": round(cpu, 1)})
            if activity != "idle" or cpu < target["threshold"]:
                self.hot_since.pop(key, None)
                continue
            self.hot_since.setdefault(key, now)
            if idle_for >= IDLE_SECONDS and now - self.hot_since[key] >= HOT_SECONDS:
                result = "would limit"
                if apply:
                    try:
                        result = limit_cpu(proc, target)
                    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                        result = "failed: " + type(exc).__name__
                report["actions"].append({"pid": proc["pid"], "unit": target["unit"],
                                          "quota_percent": target["quota"], "result": result})
        self.samples = {k: v for k, v in self.samples.items() if k in seen}
        self.hot_since = {k: v for k, v in self.hot_since.items() if k in seen}
        high_gpu = telemetry.get("gpu_busy_percent", 0) >= 90 and telemetry.get("gpu_w", 0) >= 35
        if activity == "idle" and high_gpu:
            if self.gpu_since is None:
                self.gpu_since = now
        else:
            self.gpu_since = None
        report["idle_gpu_alert"] = self.gpu_since is not None and now - self.gpu_since >= IDLE_SECONDS
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="allow bounded desktop CPU caps")
    parser.add_argument("--once", action="store_true", help="one observation, no idle window bypass")
    args = parser.parse_args()
    watchdog = Watchdog()
    STATE.parent.mkdir(parents=True, exist_ok=True)
    while True:
        procs = processes()
        activity, reason = model_activity(procs)
        candidates = []
        for proc in procs:
            # Avoid resolving every process's executable on each poll.
            if proc["argv"][0] == "/usr/bin/gnome-keyring-daemon" or re.fullmatch(
                r"/snap/snap-store/[0-9]+/bin/snap-store", proc["argv"][0]
            ):
                target = desktop_target(proc)
                if target:
                    candidates.append((proc, target))
        report = watchdog.sample(time.monotonic(), activity, candidates, sensors(), args.apply)
        report["reason"] = reason
        temporary = STATE.with_suffix(".tmp")
        temporary.write_text(json.dumps(report, indent=2) + "\n")
        temporary.replace(STATE)
        event = (activity, report["idle_gpu_alert"], json.dumps(report["actions"]))
        if event != watchdog.last_event or args.once:
            print(json.dumps(report), flush=True)
            watchdog.last_event = event
        if args.once:
            return
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
