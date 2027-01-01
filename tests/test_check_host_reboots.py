import importlib.util
import sys
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check-host-reboots.py"
SPEC = importlib.util.spec_from_file_location("check_host_reboots", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def test_check_reports_required_packages() -> None:
    completed = MODULE.subprocess.CompletedProcess(
        [], 0, "Atlas\n__FREYJA_REBOOT_REQUIRED__\nlibc6\ndbus\n", ""
    )
    with patch.object(MODULE, "_run", return_value=completed):
        result = MODULE.check_host("atlas")
    assert result.reachable is True
    assert result.reboot_required is True
    assert result.packages == ["libc6", "dbus"]


def test_check_fails_closed_on_host_key_error() -> None:
    completed = MODULE.subprocess.CompletedProcess([], 255, "", "Host key verification failed.")
    with patch.object(MODULE, "_run", return_value=completed):
        result = MODULE.check_host("vulcan")
    assert result.reachable is False
    assert result.reboot_required is None


def test_reboot_requires_explicit_confirmation() -> None:
    assert MODULE.main(["--reboot", "atlas"]) == 2


def test_reboot_uses_noninteractive_sudo() -> None:
    completed = MODULE.subprocess.CompletedProcess([], 0, "", "")
    result = MODULE.HostResult("atlas", True, True, ["libc6"])
    with patch.object(MODULE, "_run", return_value=completed) as run:
        MODULE.reboot_host(result)
    assert run.call_args.args[0][-1] == "sudo -n /usr/sbin/systemctl reboot"
    assert result.reboot_started is True
