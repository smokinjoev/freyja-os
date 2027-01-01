#!/usr/bin/env python3
"""Bounded recovery for Iris OpenCode and Cloyd-Smith services."""

from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

STATE = Path.home() / ".local/state/freyja/smith-bounded-recovery.json"
HEARTBEAT = Path.home() / ".local/state/freyja/cloyd-smith-loop.db.supervisor.json"
ALERT_ENV = Path.home() / ".config/freyja-os/smith-alert.env"
WINDOW_SECONDS = 15 * 60
COOLDOWN_SECONDS = 2 * 60
MAX_ATTEMPTS = 3

SERVICES = {
    "OpenCode": "com.freyja-os.opencode",
    "Cloyd-Smith supervisor": "com.freyja-os.cloyd-smith-loop",
}


def load_json(path: Path, default: dict) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else default
    except (OSError, json.JSONDecodeError):
        return default


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    temporary = STATE.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    temporary.replace(STATE)


def opencode_healthy() -> bool:
    try:
        urllib.request.urlopen("http://100.115.228.56:4097/", timeout=5)
        return True
    except urllib.error.HTTPError as exc:
        return exc.code < 500
    except (OSError, urllib.error.URLError):
        return False


def supervisor_healthy() -> bool:
    try:
        payload = json.loads(HEARTBEAT.read_text(encoding="utf-8"))
        return bool(payload.get("ok")) and time.time() - HEARTBEAT.stat().st_mtime < 90
    except (OSError, json.JSONDecodeError):
        return False


def alert(message: str) -> bool:
    values: dict[str, str] = {}
    try:
        for raw in ALERT_ENV.read_text(encoding="utf-8").splitlines():
            if "=" in raw and not raw.lstrip().startswith("#"):
                key, value = raw.split("=", 1)
                values[key.strip()] = value.strip()
    except OSError:
        return False
    token = values.get("SMITH_DISCORD_ALERT_BOT_TOKEN", "")
    recipient = values.get("SMITH_DISCORD_ALERT_RECIPIENT_ID", "")
    if not token or not recipient:
        return False
    headers = {"Authorization": f"Bot {token}", "Content-Type": "application/json", "User-Agent": "FreyjaSmithRecovery/1.0"}
    try:
        request = urllib.request.Request("https://discord.com/api/v10/users/@me/channels", data=json.dumps({"recipient_id": recipient}).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=15) as response:
            channel = json.loads(response.read().decode()).get("id")
        request = urllib.request.Request(f"https://discord.com/api/v10/channels/{channel}/messages", data=json.dumps({"content": message[:1800]}).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=15) as response:
            return 200 <= response.status < 300
    except (OSError, urllib.error.URLError, json.JSONDecodeError):
        return False


def restart(label: str) -> bool:
    domain = f"gui/{os.getuid()}/{label}"
    result = subprocess.run(["launchctl", "kickstart", "-k", domain], capture_output=True, text=True, timeout=20, check=False)
    return result.returncode == 0


def check(name: str, healthy: bool, state: dict, current: float) -> None:
    service = state.setdefault(name, {"attempts": [], "circuit_open": False, "alerted": False})
    if healthy:
        service.update({"attempts": [], "circuit_open": False, "alerted": False, "last_healthy": current})
        return
    attempts = [stamp for stamp in service.get("attempts", []) if current - stamp < WINDOW_SECONDS]
    service["attempts"] = attempts
    if len(attempts) >= MAX_ATTEMPTS:
        service["circuit_open"] = True
        if not service.get("alerted"):
            service["alerted"] = alert(f"Agent Smith stopped restarting {name} after three failed attempts in fifteen minutes. The service is still unhealthy and needs Joe to intervene.")
        return
    if attempts and current - attempts[-1] < COOLDOWN_SECONDS:
        return
    service["attempts"].append(current)
    service["last_restart_succeeded"] = restart(SERVICES[name])
    service["last_restart_at"] = current


def main() -> None:
    current = time.time()
    state = load_json(STATE, {})
    check("OpenCode", opencode_healthy(), state, current)
    check("Cloyd-Smith supervisor", supervisor_healthy(), state, current)
    state["updated_at"] = current
    save_state(state)


if __name__ == "__main__":
    main()
