from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from freyja.config import settings
from freyja.road_mode_app import app
from freyja.road_mode.models import BatchJobCreate
from freyja.road_mode.store import RoadModeStore


@pytest.fixture
def road_mode(monkeypatch: pytest.MonkeyPatch, tmp_path):
    token = tmp_path / "road-mode.token"
    token.write_text("test-road-token\n", encoding="utf-8")
    token.chmod(0o600)
    store = RoadModeStore(str(tmp_path / "road-mode.sqlite3"))
    monkeypatch.setattr(settings, "road_mode_enabled", True)
    monkeypatch.setattr(settings, "road_mode_token_path", str(token))
    monkeypatch.setattr(settings, "road_mode_tailscale_only", False)
    monkeypatch.setattr(settings, "road_mode_database_path", str(tmp_path / "road-mode.sqlite3"))
    monkeypatch.setattr("freyja.road_mode.api.store", store)
    return TestClient(app, client=("192.0.2.10", 12345)), store, {"Authorization": "Bearer test-road-token"}


def test_road_mode_fails_closed_when_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "road_mode_enabled", False)
    response = TestClient(app).get("/road-mode/status")
    assert response.status_code == 404


def test_road_mode_rejects_bad_token(road_mode) -> None:
    client, _, _ = road_mode
    response = client.get("/road-mode/status", headers={"Authorization": "Bearer wrong"})
    assert response.status_code == 401


def test_one_time_pairing_issues_scoped_device_token(road_mode) -> None:
    client, store, _ = road_mode
    code = store.create_pairing_code()
    paired = client.post(
        "/road-mode/pair", json={"code": code, "device_name": "Joe phone"}
    )
    assert paired.status_code == 200
    token = paired.json()["device_token"]
    assert token
    assert client.get(
        "/road-mode/status", headers={"Authorization": f"Bearer {token}"}
    ).status_code == 200
    reused = client.post(
        "/road-mode/pair", json={"code": code, "device_name": "Second phone"}
    )
    assert reused.status_code == 401


def test_playback_round_trip(road_mode) -> None:
    client, _, headers = road_mode
    payload = {
        "item_id": "librivox-42",
        "source": "librivox",
        "title": "A Road Book",
        "chapter": 3,
        "position_seconds": 91.5,
        "duration_seconds": 600,
    }
    saved = client.put("/road-mode/playback", headers=headers, json=payload)
    assert saved.status_code == 200
    loaded = client.get("/road-mode/playback/librivox-42", headers=headers)
    assert loaded.status_code == 200
    assert loaded.json()["chapter"] == 3
    assert loaded.json()["position_seconds"] == 91.5


def test_batch_queue_is_idempotent_and_idle_only(
    road_mode, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, store, headers = road_mode
    payload = {
        "kind": "translate",
        "source": "gutenberg",
        "source_url": "https://www.gutenberg.org/ebooks/84",
        "title": "Frankenstein",
        "source_language": "en",
        "target_language": "es",
    }
    monkeypatch.setattr(settings, "road_mode_max_queued_jobs", 1)
    first = client.post("/road-mode/jobs", headers=headers, json=payload)
    second = client.post("/road-mode/jobs", headers=headers, json=payload)
    assert first.status_code == 200
    assert second.json()["job_id"] == first.json()["job_id"]

    monkeypatch.setattr(settings, "road_mode_batch_enabled", True)
    assert store.claim_next_if_idle(interactive_busy=True, model_busy=False) is None
    claimed = store.claim_next_if_idle(interactive_busy=False, model_busy=False)
    assert claimed is not None
    assert claimed.status == "running"


def test_road_chat_is_forced_local(road_mode, monkeypatch: pytest.MonkeyPatch) -> None:
    client, _, headers = road_mode
    captured = {}

    async def execute(request):
        captured["request"] = request
        return SimpleNamespace(
            response="Road-ready response",
            decision=SimpleNamespace(model="local-road-model", request_id="request-1"),
        )

    monkeypatch.setattr("freyja.road_mode.api.router.execute", execute)
    response = client.post(
        "/road-mode/chat", headers=headers, json={"prompt": "Keep me company"}
    )
    assert response.status_code == 200
    assert response.json()["response"] == "Road-ready response"
    assert captured["request"].provider == "local"
    assert captured["request"].privacy == "private"
    assert captured["request"].tools_required is False


def test_tailscale_gate_rejects_unrecognized_client(
    road_mode, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, headers = road_mode
    monkeypatch.setattr(settings, "road_mode_tailscale_only", True)
    response = client.get("/road-mode/status", headers=headers)
    assert response.status_code == 403
