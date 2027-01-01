"""Approved, fixed-target macOS application installation on Iris."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path.home() / ".local/state/freyja/app-installer"
DEST = Path("/Applications/Open WebUI Tether.app")
API = "https://api.github.com/repos/open-webui/tether/releases/latest"
MAX_BYTES = 300 * 1024 * 1024
TTL = 3600


def _request(url: str):
    return urllib.request.urlopen(urllib.request.Request(url, headers={
        "User-Agent": "Freyja-Iris-Installer", "Accept": "application/vnd.github+json" if url == API else "*/*"
    }), timeout=45)


@contextmanager
def _locked():
    ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    if ROOT.stat().st_uid != os.getuid() or ROOT.stat().st_mode & 0o077:
        raise ValueError("Installer state directory must be private to the host user.")
    with (ROOT / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _path(plan_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", plan_id):
        raise ValueError("Invalid plan ID.")
    return ROOT / (plan_id + ".json")


def _save(plan: dict) -> None:
    path = _path(plan["plan_id"])
    tmp = path.with_suffix(".tmp")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(plan, f, indent=2)
    os.replace(tmp, path)


def _load(plan_id: str) -> dict:
    plan = json.loads(_path(plan_id).read_text())
    if time.time() > plan["expires_at"]:
        raise ValueError("Plan expired; request a new preview.")
    return plan


def preview(app: str = "tether") -> dict:
    if app.lower() != "tether":
        raise ValueError("Only Tether is supported.")
    if platform.system() != "Darwin":
        raise ValueError("Installer must run on macOS.")
    arch = platform.machine()
    names = {"arm64": "tether-arm64.dmg", "x86_64": "tether-x64.dmg"}
    if arch not in names:
        raise ValueError("Unsupported Mac architecture.")
    with _request(API) as response:
        release = json.loads(response.read(2 * 1024 * 1024))
    assets = [a for a in release["assets"] if a["name"] == names[arch]]
    if len(assets) != 1:
        raise ValueError("No unique matching Tether DMG in the latest release.")
    asset = assets[0]
    digest = asset.get("digest") or ""
    url = asset["browser_download_url"]
    parsed = urlparse(url)
    if (parsed.scheme != "https" or parsed.netloc != "github.com"
            or not parsed.path.startswith("/open-webui/tether/releases/download/")
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
            or not 0 < asset["size"] <= MAX_BYTES):
        raise ValueError("Release asset lacks a valid official URL, size or SHA-256 digest.")
    plan = {
        "plan_id": uuid.uuid4().hex, "app": "tether", "version": release["tag_name"],
        "architecture": arch, "url": url, "sha256": digest[7:], "size": asset["size"],
        "destination": str(DEST), "launch": True, "state": "pending_approval",
        "expires_at": time.time() + TTL,
    }
    with _locked():
        _save(plan)
    return {"ok": True, "plan": plan, "approval": "Host user must approve this plan in the local terminal."}


def approve(plan_id: str) -> None:
    if not sys.stdin.isatty():
        raise ValueError("Approval requires an interactive host terminal.")
    with _locked():
        plan = _load(plan_id)
        if plan["state"] != "pending_approval":
            raise ValueError("Plan is not awaiting approval.")
        print(json.dumps(plan, indent=2))
        if input(f"Type APPROVE {plan_id} to install and launch: ") != f"APPROVE {plan_id}":
            raise ValueError("Approval cancelled.")
        plan["state"] = "approved"
        _save(plan)
    print("Approved. The agent can now call app.install with this plan ID.")


def _run(args: list[str], timeout: int = 120) -> None:
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if p.returncode:
        raise RuntimeError(f"{Path(args[0]).name} failed: {(p.stderr or p.stdout)[-1200:]}")


def install(plan_id: str) -> dict:
    if platform.system() != "Darwin":
        raise ValueError("Installer must run on macOS.")
    with _locked():
        plan = _load(plan_id)
        if plan["state"] != "approved":
            raise ValueError("Plan must be approved in the host terminal before installation.")
        if DEST.exists() or DEST.is_symlink():
            raise ValueError("Tether already exists; this tool does not overwrite applications.")
        plan["state"] = "installing"
        _save(plan)
        try:
            with tempfile.TemporaryDirectory(prefix="freyja-tether-") as td:
                base = Path(td)
                dmg, mount = base / "tether.dmg", base / "mount"
                mount.mkdir()
                h, count = hashlib.sha256(), 0
                with _request(plan["url"]) as response, dmg.open("wb") as out:
                    while chunk := response.read(1024 * 1024):
                        count += len(chunk)
                        if count > plan["size"] or count > MAX_BYTES:
                            raise ValueError("Download exceeded expected size.")
                        h.update(chunk)
                        out.write(chunk)
                if count != plan["size"] or h.hexdigest() != plan["sha256"]:
                    raise ValueError("Download failed size or SHA-256 verification.")
                _run(["/usr/bin/hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen", "-mountpoint", str(mount), str(dmg)])
                try:
                    app = mount / DEST.name
                    if not app.is_dir() or app.is_symlink():
                        raise ValueError("Expected Tether.app was not found.")
                    _run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(app)])
                    _run(["/usr/sbin/spctl", "--assess", "--type", "execute", str(app)])
                    # Stage on the destination volume so a failed copy cannot leave a partial app.
                    with tempfile.TemporaryDirectory(prefix=".freyja-tether-", dir=DEST.parent) as staging:
                        staged = Path(staging) / "Tether.app"
                        _run(["/usr/bin/ditto", str(app), str(staged)], 300)
                        if DEST.exists() or DEST.is_symlink():
                            raise ValueError("Destination appeared during installation.")
                        staged.rename(DEST)
                finally:
                    _run(["/usr/bin/hdiutil", "detach", str(mount)])
            plan["state"] = "installed"
            _save(plan)
        except Exception:
            plan["state"] = "failed"
            _save(plan)
            raise
    try:
        _run(["/usr/bin/open", "-a", str(DEST)])
        return {"ok": True, "installed": str(DEST), "launched": True}
    except Exception as exc:
        return {"ok": True, "installed": str(DEST), "launched": False, "launch_error": str(exc)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["approve"])
    parser.add_argument("plan_id")
    args = parser.parse_args()
    try:
        approve(args.plan_id)
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
