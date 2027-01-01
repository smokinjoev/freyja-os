import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/vulcan-idle-watchdog.py"
SPEC = importlib.util.spec_from_file_location("vulcan_idle_watchdog", SCRIPT)
watchdog = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(watchdog)


def candidate(t, start=1):
    return ({"pid": 123, "start": start, "ticks": int(t * watchdog.os.sysconf("SC_CLK_TCK"))},
            {"unit": "gnome-keyring-daemon.service", "threshold": 60, "quota": 20})


def test_sustained_idle_hog_is_limited_only_after_grace(monkeypatch):
    calls = []
    monkeypatch.setattr(watchdog, "limit_cpu", lambda *args: calls.append(args) or "limited")
    guard = watchdog.Watchdog()
    for t in range(0, 300, 30):
        assert guard.sample(t, "idle", [candidate(t)], {}, True)["actions"] == []
    result = guard.sample(300, "idle", [candidate(300)], {}, True)
    assert result["actions"][0]["result"] == "limited"
    assert len(calls) == 1


def test_busy_and_unknown_never_act_and_reset_grace(monkeypatch):
    monkeypatch.setattr(watchdog, "limit_cpu", lambda *args: (_ for _ in ()).throw(AssertionError()))
    for activity in ("busy", "unknown"):
        guard = watchdog.Watchdog()
        for t in range(0, 900, 30):
            assert guard.sample(t, activity, [candidate(t)], {}, True)["actions"] == []
        assert guard.sample(900, "idle", [candidate(900)], {}, True)["idle_seconds"] == 0


def test_transient_cpu_spike_and_reused_pid_do_not_trigger():
    guard = watchdog.Watchdog()
    guard.sample(0, "idle", [candidate(0)], {})
    assert not guard.sample(300, "idle", [candidate(300)], {})["actions"]
    assert not guard.sample(330, "idle", [candidate(330, start=2)], {})["actions"]
    assert not guard.sample(360, "idle", [candidate(330, start=2)], {})["actions"]


def test_new_request_resets_nearly_complete_idle_window():
    guard = watchdog.Watchdog()
    for t in range(0, 300, 30):
        guard.sample(t, "idle", [candidate(t)], {})
    guard.sample(300, "busy", [candidate(300)], {})
    for t in range(330, 630, 30):
        assert not guard.sample(t, "idle", [candidate(t)], {})["actions"]
    assert guard.sample(630, "idle", [candidate(630)], {})["actions"]


def test_restart_resets_idle_window_and_dry_run_never_applies(monkeypatch):
    monkeypatch.setattr(watchdog, "limit_cpu", lambda *args: (_ for _ in ()).throw(AssertionError()))
    guard = watchdog.Watchdog()
    for t in range(0, 330, 30):
        result = guard.sample(t, "idle", [candidate(t)], {})
    assert result["actions"][0]["result"] == "would limit"
    assert watchdog.Watchdog().sample(600, "idle", [candidate(600)], {}, True)["actions"] == []


def test_gpu_alert_requires_sustained_idle_and_power():
    guard = watchdog.Watchdog()
    telemetry = {"gpu_busy_percent": 100, "gpu_w": 47}
    assert not guard.sample(0, "idle", [], telemetry)["idle_gpu_alert"]
    assert guard.sample(300, "idle", [], telemetry)["idle_gpu_alert"]
    assert not guard.sample(301, "busy", [], telemetry)["idle_gpu_alert"]
    assert not guard.sample(900, "idle", [], {"gpu_busy_percent": 100, "gpu_w": 5})["idle_gpu_alert"]


def runner():
    return {"argv": ["/usr/local/lib/ollama/llama-server", "--port", "12345"]}


def test_model_probe_checks_slots_not_just_loaded_models(monkeypatch):
    def get(url):
        if url.endswith("/slots"):
            return [{"is_processing": True}]
        return {"models": [{}] if ":11434/" in url else []}
    monkeypatch.setattr(watchdog, "get_json", get)
    assert watchdog.model_activity([runner()])[0] == "busy"
    assert watchdog.model_activity([])[0] == "unknown"


def test_model_probe_fails_closed_on_errors_or_missing_slots(monkeypatch):
    monkeypatch.setattr(watchdog, "get_json", lambda url: (_ for _ in ()).throw(OSError()))
    assert watchdog.model_activity([])[0] == "unknown"
    monkeypatch.setattr(watchdog, "get_json", lambda url: [] if url.endswith("/slots") else
                        {"models": [{}] if ":11434/" in url else []})
    assert watchdog.model_activity([runner()])[0] == "unknown"


def test_loaded_but_idle_models_permit_desktop_protection(monkeypatch):
    monkeypatch.setattr(watchdog, "get_json", lambda url: [{"is_processing": False}] if url.endswith("/slots") else
                        {"models": [{}] if ":11434/" in url else []})
    assert watchdog.model_activity([runner()])[0] == "idle"


@pytest.mark.parametrize("slots", [[None], [{}], [{"is_processing": "false"}]])
def test_malformed_slots_are_unknown(monkeypatch, slots):
    monkeypatch.setattr(watchdog, "get_json", lambda url: slots if url.endswith("/slots") else
                        {"models": [{}] if ":11434/" in url else []})
    assert watchdog.model_activity([runner()])[0] == "unknown"


def test_action_rechecks_model_activity(monkeypatch):
    proc, target = candidate(300)
    monkeypatch.setattr(watchdog, "read_process", lambda path: proc)
    monkeypatch.setattr(watchdog, "desktop_target", lambda p: target)
    monkeypatch.setattr(watchdog, "processes", lambda: [])
    monkeypatch.setattr(watchdog, "model_activity", lambda p: ("busy", "model is processing"))
    assert watchdog.limit_cpu(proc, target) == "skipped: model activity changed"


def test_action_rechecks_pid_identity(monkeypatch):
    proc, target = candidate(300)
    monkeypatch.setattr(watchdog, "read_process", lambda path: {**proc, "start": 2})
    assert watchdog.limit_cpu(proc, target) == "skipped: process changed"


@pytest.mark.parametrize("exe,unit,allowed", [
    ("/usr/bin/gnome-keyring-daemon", "gnome-keyring-daemon.service", True),
    ("/snap/snap-store/1419/bin/snap-store", "snap.snap-store.show-updates-abcd.scope", True),
    ("/usr/bin/gnome-keyring-daemon", "freyja-ollama-multi.service", False),
    ("/tmp/gnome-keyring-daemon", "gnome-keyring-daemon.service", False),
    ("/usr/local/lib/ollama/llama-server", "freyja-ollama-multi.service", False),
    ("/snap/snap-store/1419/bin/snap-store", "app.slice", False),
])
def test_only_exact_desktop_executables_and_dedicated_units_allowed(tmp_path, monkeypatch, exe, unit, allowed):
    monkeypatch.setattr(watchdog, "PROC", tmp_path)
    path = tmp_path / "123"
    path.mkdir()
    uid = watchdog.os.getuid()
    (path / "cgroup").write_text(f"0::/user.slice/user-{uid}.slice/user@{uid}.service/app.slice/{unit}\n")
    monkeypatch.setattr(Path, "resolve", lambda self, strict=False: Path(exe))
    assert bool(watchdog.desktop_target({"pid": 123})) is allowed


@pytest.mark.parametrize("existing,expected", [("max 100000", "limited"), ("10000 100000", "already limited")])
def test_quota_is_verified_and_never_raises_existing_limit(monkeypatch, existing, expected):
    proc, target = candidate(300)
    target["group"] = "/test"
    monkeypatch.setattr(watchdog, "read_process", lambda path: proc)
    monkeypatch.setattr(watchdog, "desktop_target", lambda p: target)
    monkeypatch.setattr(watchdog, "processes", lambda: [])
    monkeypatch.setattr(watchdog, "model_activity", lambda p: ("idle", ""))
    values = iter([existing, "20000 100000"])
    monkeypatch.setattr(Path, "read_text", lambda self: next(values))
    commands = []
    monkeypatch.setattr(watchdog.subprocess, "run", lambda cmd, **kwargs: commands.append(cmd))
    assert watchdog.limit_cpu(proc, target) == expected
    assert len(commands) == (1 if expected == "limited" else 0)
    if commands:
        assert commands[0] == ["systemctl", "--user", "set-property", "--runtime",
                               "gnome-keyring-daemon.service", "CPUQuota=20%"]
