from __future__ import annotations

import json

import httpx

from freyja.vulcan_mcp import (
    GatewayConfig,
    GatewayIdentity,
    VulcanToolGateway,
    reset_request_identity,
    set_request_identity,
)


def _gateway(handler) -> VulcanToolGateway:
    gateway = VulcanToolGateway(GatewayConfig(director_url="http://director", media_url="http://media"))
    gateway._transport = handler
    return gateway


async def test_search_returns_relevant_tools_without_full_catalog(monkeypatch) -> None:
    gateway = VulcanToolGateway()
    gateway._catalog = [
        {"name": "get_weather", "description": "Live weather", "input_schema": {"type": "object"}, "tags": ["weather"], "source": "director"},
        {"name": "apple_music_play_query", "description": "Play Apple Music", "input_schema": {"type": "object"}, "tags": ["apple", "music"], "source": "director"},
        {"name": "repository_status", "description": "Git status", "input_schema": {"type": "object"}, "tags": ["coding"], "source": "director"},
    ]
    gateway._catalog_at = float("inf")

    result = await gateway.search("what is the forecast", limit=2)

    assert result["matches"][0]["name"] == "get_weather"
    assert len(result["matches"]) <= 2


async def test_current_apple_music_query_prefers_read_only_status() -> None:
    gateway = VulcanToolGateway()
    gateway._catalog = [
        {"name": "apple_music_play_query", "description": "Play Apple Music", "input_schema": {"type": "object"}, "tags": ["apple", "music"], "source": "director"},
        {"name": "apple_music_current_track", "description": "Current Apple Music player state", "input_schema": {"type": "object"}, "tags": ["apple", "music", "read-only"], "source": "director"},
    ]
    gateway._catalog_at = float("inf")

    result = await gateway.search("Apple Music current player state track")

    assert result["matches"][0]["name"] == "apple_music_current_track"


async def test_approval_tool_is_blocked_before_backend_call() -> None:
    gateway = VulcanToolGateway()
    gateway._catalog = [{
        "name": "apple_music_play_query",
        "description": "Play music",
        "input_schema": {"type": "object"},
        "confirmation_policy": "operator_approval_required",
        "source": "director",
    }]
    gateway._catalog_at = float("inf")

    result = await gateway.call("apple_music_play_query", {"query": "Bowie"})
    payload = json.loads(result[0].text)

    assert payload["error_code"] == "approval_required"
    assert payload["approval_required"] is True


async def test_missing_tool_is_reported_accurately() -> None:
    gateway = VulcanToolGateway()
    gateway._catalog = []
    gateway._catalog_at = float("inf")

    async def fixed_catalog(*, refresh=False):
        return []

    gateway.catalog = fixed_catalog  # type: ignore[method-assign]
    result = await gateway.call("not_real", {})
    payload = json.loads(result[0].text)

    assert payload == {
        "ok": False,
        "error": "Tool 'not_real' was not found. Search the catalog again.",
        "error_code": "tool_not_found",
    }


async def test_common_weather_alias_defaults_to_current(monkeypatch) -> None:
    gateway = VulcanToolGateway()
    gateway._catalog = [{
        "name": "get_weather",
        "description": "Weather",
        "input_schema": {"type": "object"},
        "confirmation_policy": "none",
        "source": "director",
    }]
    gateway._catalog_at = float("inf")
    captured = {}

    async def fake_call(name, arguments, *, confirmed):
        captured.update(name=name, arguments=arguments, confirmed=confirmed)
        return []

    monkeypatch.setattr(gateway, "_call_director", fake_call)
    await gateway.call("weather", {"location": "Boston"})

    assert captured == {
        "name": "get_weather",
        "arguments": {"location": "Boston", "request_type": "current"},
        "confirmed": False,
    }


async def test_legacy_home_memory_name_routes_to_scoped_adapter(monkeypatch) -> None:
    gateway = VulcanToolGateway()
    gateway._catalog = [{
        "name": "freyja_home_memory_search",
        "description": "Memory",
        "input_schema": {"type": "object"},
        "confirmation_policy": "none",
        "source": "atlas-home-memory",
    }]
    gateway._catalog_at = float("inf")
    captured = {}

    async def fake_search(arguments):
        captured.update(arguments)
        return []

    monkeypatch.setattr(gateway, "_home_memory_search", fake_search)
    await gateway.call("mcp__vulcan__search_memories", {"query": "architecture"})

    assert captured == {"query": "architecture"}


async def test_repeated_discovery_is_stable_and_bounded() -> None:
    gateway = VulcanToolGateway()
    gateway._catalog = [
        {"name": f"tool_{index}", "description": "weather helper", "input_schema": {"type": "object"}, "source": "director"}
        for index in range(35)
    ]
    gateway._catalog_at = float("inf")

    first = await gateway.search("weather")
    second = await gateway.search("weather")

    assert first == second
    assert first["catalog_count"] == 35
    assert first["match_count"] == 3


async def test_unreachable_backend_is_not_reported_as_success() -> None:
    gateway = VulcanToolGateway(GatewayConfig(director_url="http://127.0.0.1:1", timeout_seconds=0.1))
    gateway._catalog = [{
        "name": "example_tool",
        "description": "Example",
        "input_schema": {"type": "object"},
        "confirmation_policy": "none",
        "source": "director",
    }]
    gateway._catalog_at = float("inf")

    result = await gateway.call("example_tool", {})
    payload = json.loads(result[0].text)

    assert payload["ok"] is False
    assert payload["error_code"] == "backend_unavailable"


async def test_authenticated_request_identity_reaches_director(monkeypatch) -> None:
    gateway = VulcanToolGateway()
    gateway._catalog = [{
        "name": "example_tool", "description": "Example", "input_schema": {"type": "object"},
        "confirmation_policy": "none", "source": "director",
    }]
    gateway._catalog_at = float("inf")
    captured = {}

    class Response:
        is_error = False
        def json(self):
            return {"output": {"ok": True}}

    class Client:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
        async def post(self, *args, **kwargs):
            captured.update(kwargs["json"])
            return Response()

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: Client())
    token = set_request_identity(GatewayIdentity("benedict", "beth", "family-member:beth"))
    try:
        await gateway.call("example_tool", {})
    finally:
        reset_request_identity(token)

    assert captured["actor"] == "benedict"
    assert captured["metadata"]["person"] == {"person_id": "beth"}
    assert captured["metadata"]["memory_principal"]["client_subject"] == "family-member:beth"


async def test_home_memory_personal_scope_is_derived_from_authenticated_person(monkeypatch) -> None:
    gateway = VulcanToolGateway()
    captured = {}

    class Response:
        def raise_for_status(self): return None
        def json(self): return {"records": []}

    class Client:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
        async def get(self, *args, **kwargs):
            captured.update(kwargs)
            return Response()

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: Client())
    token = set_request_identity(GatewayIdentity("benedict", "beth", "family-member:beth"))
    try:
        await gateway._home_memory_search({"scope": "personal", "query": "school"})
    finally:
        reset_request_identity(token)

    assert captured["params"]["scope"] == "personal:beth"
    assert captured["headers"]["x-freyja-client-subject"] == "person:beth"
    assert captured["headers"]["x-freyja-account-owner"] == "beth"


async def test_home_memory_rejects_cross_person_private_scope(monkeypatch) -> None:
    gateway = VulcanToolGateway()
    token = set_request_identity(GatewayIdentity("benedict", "beth", "family-member:beth"))
    try:
        result = await gateway._home_memory_search({"scope": "personal:joe", "query": "bank"})
    finally:
        reset_request_identity(token)

    payload = json.loads(result[0].text)
    assert payload["ok"] is False
    assert payload["error_code"] == "forbidden"
