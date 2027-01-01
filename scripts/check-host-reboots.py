#!/usr/bin/env python3
"""Check Atlas/Vulcan for reboot-required markers and optionally reboot them.

The default operation is read-only.  Reboots require both ``--reboot`` and
``--yes`` and use ``sudo -n`` so unattended runs fail closed unless the host
has an intentionally narrow sudoers rule.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import asdict, dataclass


DEFAULT_HOSTS = ("atlas", "vulcan-1.tail3995b4.ts.net")
REMOTE_CHECK = (
    "hostname; "
    "if test -e /var/run/reboot-required; then "
    "echo __FREYJA_REBOOT_REQUIRED__; "
    "cat /var/run/reboot-required.pkgs 2>/dev/null || true; "
    "else echo __FREYJA_NO_REBOOT_REQUIRED__; fi"
)


@dataclass
class HostResult:
    host: str
    reachable: bool
    reboot_required: bool | None
    packages: list[str]
    reboot_requested: bool = False
    reboot_started: bool = False
    error: str = ""


def _run(command: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def check_host(host: str, timeout: int = 15) -> HostResult:
    try:
        completed = _run(
            [
                "ssh",
                "-o",
                "BatchMode=yes",
                "-o",
                f"ConnectTimeout={min(timeout, 10)}",
                host,
                REMOTE_CHECK,
            ],
            timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return HostResult(host, False, None, [], error=str(exc))

    if completed.returncode != 0:
        error = completed.stderr.strip() or f"ssh exited {completed.returncode}"
        return HostResult(host, False, None, [], error=error)

    lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
    required_marker = "__FREYJA_REBOOT_REQUIRED__"
    clear_marker = "__FREYJA_NO_REBOOT_REQUIRED__"
    if required_marker in lines:
        marker_index = lines.index(required_marker)
        packages = list(dict.fromkeys(lines[marker_index + 1 :]))
        return HostResult(host, True, True, packages)
    if clear_marker in lines:
        return HostResult(host, True, False, [])
    return HostResult(host, True, None, [], error="remote check returned no status marker")


def reboot_host(result: HostResult, timeout: int = 15) -> HostResult:
    result.reboot_requested = True
    try:
        completed = _run(
            [
                "ssh",
                "-o",
                "BatchMode=yes",
                "-o",
                f"ConnectTimeout={min(timeout, 10)}",
                result.host,
                "sudo -n /usr/sbin/systemctl reboot",
            ],
            timeout,
        )
    except subprocess.TimeoutExpired:
        # A successful reboot may tear down SSH before it returns.
        result.reboot_started = True
        return result
    except OSError as exc:
        result.error = str(exc)
        return result

    result.reboot_started = completed.returncode == 0 or completed.returncode == 255
    if not result.reboot_started:
        result.error = completed.stderr.strip() or f"reboot ssh exited {completed.returncode}"
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hosts", nargs="*", default=list(DEFAULT_HOSTS))
    parser.add_argument("--reboot", action="store_true", help="reboot hosts that require it")
    parser.add_argument("--yes", action="store_true", help="confirm unattended reboot")
    parser.add_argument("--json", action="store_true", help="emit machine-readable output")
    parser.add_argument("--timeout", type=int, default=15)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.reboot and not args.yes:
        print("--reboot requires --yes", file=sys.stderr)
        return 2

    results = [check_host(host, args.timeout) for host in args.hosts]
    if args.reboot:
        results = [reboot_host(item, args.timeout) if item.reboot_required else item for item in results]

    if args.json:
        print(json.dumps([asdict(item) for item in results], indent=2))
    else:
        for item in results:
            if not item.reachable:
                print(f"{item.host}: unreachable ({item.error})")
            elif item.reboot_required:
                packages = ", ".join(item.packages) or "package list unavailable"
                action = "reboot started" if item.reboot_started else "reboot required"
                print(f"{item.host}: {action} ({packages})")
                if item.error:
                    print(f"  {item.error}")
            elif item.reboot_required is False:
                print(f"{item.host}: no reboot required")
            else:
                print(f"{item.host}: status unknown ({item.error})")

    return 1 if any(not item.reachable or item.reboot_required is None or item.error for item in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
