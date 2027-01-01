import importlib.util
from pathlib import Path

from fastapi.testclient import TestClient


def module():
    path = Path(__file__).parents[1] / "deploy/local-media/server.py"
    spec = importlib.util.spec_from_file_location("local_media_server", path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def test_requires_secret_and_validates_limits(monkeypatch):
    m = module()
    client = TestClient(m.app)
    assert client.get("/health").status_code == 401
    monkeypatch.setenv("MEDIA_API_KEY", "test-secret")
    auth = {"Authorization": "Bearer test-secret"}
    assert client.get("/health", headers=auth).json()["local_only"]
    assert client.post("/generate", headers=auth, json={"kind": "music", "prompt": "piano", "seconds": 1000}).status_code == 422
    assert client.post("/generate", headers=auth, json={"kind": "shell", "prompt": "anything"}).status_code == 422


def test_busy_request_does_not_start_worker(monkeypatch):
    m = module()
    monkeypatch.setenv("MEDIA_API_KEY", "test-secret")
    m.gate.acquire()
    try:
        response = TestClient(m.app).post("/generate", headers={"Authorization": "Bearer test-secret"},
                                        json={"kind": "image", "prompt": "landscape"})
        assert response.status_code == 409
    finally:
        m.gate.release()


def test_worker_timeout_releases_gate(monkeypatch):
    m = module()
    monkeypatch.setenv("MEDIA_API_KEY", "test-secret")
    def timeout(*args, **kwargs):
        assert kwargs["env"]["HF_HUB_OFFLINE"] == "1"
        raise m.subprocess.TimeoutExpired("worker", 900)
    monkeypatch.setattr(m.subprocess, "run", timeout)
    response = TestClient(m.app).post("/generate", headers={"Authorization": "Bearer test-secret"},
                                    json={"kind": "image", "prompt": "landscape"})
    assert response.status_code == 504
    assert not m.gate.locked()
