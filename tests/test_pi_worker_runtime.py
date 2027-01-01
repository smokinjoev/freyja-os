import time

from freyja.tools import pi_worker_runtime as pi


def test_feedback_respects_active_worker(monkeypatch, tmp_path):
    monkeypatch.setattr(pi, "_state_root", lambda: tmp_path)
    job_id = "pi-aaaaaaaaaaaa"
    path = pi._job_path(job_id)
    pi._save_job(path, {"job_id": job_id, "state": "completed", "iteration": 1,
                        "created_at": time.time(), "goal": "example"})
    monkeypatch.setattr(pi, "_pi_worker_status_locked", lambda _: {"ok": True, "state": "completed"})
    monkeypatch.setattr(pi, "_has_active_worker", lambda: "pi-bbbbbbbbbbbb")
    monkeypatch.setattr(pi, "_start_process", lambda *a, **k: (_ for _ in ()).throw(AssertionError("launched")))
    result = pi.pi_worker_feedback({"job_id": job_id, "feedback": "continue"})
    assert result["state"] == "busy"
    assert result["active_job_id"] == "pi-bbbbbbbbbbbb"


def test_feedback_uses_updated_terminal_state(monkeypatch, tmp_path):
    monkeypatch.setattr(pi, "_state_root", lambda: tmp_path)
    job_id = "pi-aaaaaaaaaaaa"
    path = pi._job_path(job_id)
    job = {"job_id": job_id, "state": "running", "iteration": 1, "created_at": time.time()}
    pi._save_job(path, job)

    def status(_):
        pi._save_job(path, dict(job, state="failed"))
        return {"ok": True, "state": "failed"}

    monkeypatch.setattr(pi, "_pi_worker_status_locked", status)
    result = pi.pi_worker_feedback({"job_id": job_id, "feedback": "continue"})
    assert result["ok"] is False
    assert result["state"] == "failed"


def test_worker_operations_share_lock(monkeypatch, tmp_path):
    monkeypatch.setattr(pi, "_state_root", lambda: tmp_path)
    with pi._worker_lock():
        result = pi.pi_worker_start({"goal": "example", "task": "example"})
        assert result["state"] == "busy"


def test_direct_core_http_cannot_launch_pi():
    from fastapi.testclient import TestClient
    from freyja.core import app

    client = TestClient(app)
    assert not any(name.startswith("pi.") for name in client.get("/tools").json()["tools"])
    response = client.post("/tools/call", json={"tool": "pi.start", "arguments": {}})
    assert response.status_code == 403
