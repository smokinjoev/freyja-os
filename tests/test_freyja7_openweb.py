from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

import freyja.main as main_module
from freyja.background_jobs import BackgroundJobManager
from freyja.main import app
from freyja.router import RoutingDecision, RoutingResult


def test_openweb_lists_only_one_freyja_model() -> None:
    with TestClient(app) as client:
        response = client.get("/v1/models")

    assert response.status_code == 200
    assert [model["id"] for model in response.json()["data"]] == ["freyja"]


def test_openweb_greeting_never_calls_router() -> None:
    with patch.object(main_module.router, "execute", new_callable=AsyncMock) as execute:
        with TestClient(app) as client:
            response = client.post(
                "/v1/chat/completions",
                json={"model": "freyja", "messages": [{"role": "user", "content": "Hello!"}]},
            )

    assert response.status_code == 200
    assert response.json()["choices"][0]["message"]["content"] == "Hello. I'm here."
    execute.assert_not_awaited()


def test_openweb_unmatched_request_queues_vulcan_and_status_returns_result(monkeypatch) -> None:
    monkeypatch.setattr(main_module, "background_jobs", BackgroundJobManager())
    result = RoutingResult(
        decision=RoutingDecision(
            provider="local_reasoning",
            model="heavy",
            reason="fixed Vulcan fallback",
            privacy_classification="routine",
        ),
        response="The finished Vulcan answer.",
    )

    with patch.object(main_module.router, "execute", new_callable=AsyncMock, return_value=result) as execute:
        with TestClient(app) as client:
            submitted = client.post(
                "/v1/chat/completions",
                json={
                    "model": "freyja",
                    "messages": [{"role": "user", "content": "Help me reason through this decision"}],
                },
            )
            status = client.post(
                "/v1/chat/completions",
                json={
                    "model": "freyja",
                    "messages": [{"role": "user", "content": "Is Vulcan finished?"}],
                },
            )

    assert submitted.status_code == 200
    assert "I sent that to Vulcan as job" in submitted.json()["choices"][0]["message"]["content"]
    assert status.status_code == 200
    assert status.json()["choices"][0]["message"]["content"] == "The finished Vulcan answer."
    assert execute.await_args.kwargs["memory_principal"] is None
