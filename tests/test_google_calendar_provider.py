"""Google integration checks using synthetic credentials and mocked HTTP only."""

import asyncio
import json
import stat
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from freyja.calendar import CalendarEvent, CalendarService, GoogleCalendarProvider
from freyja.calendar import providers
from freyja.config import settings
from freyja.tools.calendar import build_calendar_service


@pytest.fixture
def mock_http(monkeypatch):
    client_type = httpx.AsyncClient

    def install(handler):
        monkeypatch.setattr(
            providers.httpx, "AsyncClient",
            lambda **kwargs: client_type(transport=httpx.MockTransport(handler), **kwargs),
        )

    return install


def test_optional_google_construction_preserves_apple(monkeypatch):
    monkeypatch.setattr(settings, "calendar_default_provider", "memory")
    monkeypatch.setattr(settings, "apple_calendar_enabled", False)
    monkeypatch.setenv("GOOGLE_CALENDAR_ENABLED", "false")
    assert build_calendar_service()._default_provider_name == "memory"
    monkeypatch.setenv("GOOGLE_CALENDAR_ENABLED", "true")
    monkeypatch.delenv("GOOGLE_CALENDAR_FAMILY_ID", raising=False)
    with pytest.raises(ValueError, match="FAMILY_ID"):
        build_calendar_service()
    monkeypatch.setenv("GOOGLE_CALENDAR_FAMILY_ID", "family@example.test")
    monkeypatch.delenv("GOOGLE_CALENDAR_TOKEN_PATH", raising=False)
    service = build_calendar_service()
    assert service._default_provider_name == "google"
    assert str(service._providers["google"].token_path) == "/app/data/google-calendar/google-calendar-oauth-token.json"
    monkeypatch.setattr(settings, "calendar_default_provider", "apple")
    monkeypatch.setattr(settings, "apple_calendar_enabled", True)
    monkeypatch.setattr(settings, "apple_calendar_backend", "macagent")
    service = build_calendar_service()
    assert service._default_provider_name == "apple"
    assert "google" not in service._providers


async def test_oauth_refresh_is_cached_atomic_and_private(tmp_path, mock_http):
    client_path = tmp_path / "client.json"
    token_path = tmp_path / "token.json"
    client_path.write_text(json.dumps({"installed": {"client_id": "synthetic", "client_secret": "synthetic"}}))
    token_path.write_text(json.dumps({"refresh_token": "synthetic-refresh"}))
    requests = []

    def handle(request):
        requests.append(request)
        assert request.url == "https://oauth2.googleapis.com/token"
        assert b"refresh_token=synthetic-refresh" in request.content
        return httpx.Response(200, json={"access_token": "synthetic-access", "expires_in": 3600})

    mock_http(handle)
    provider = GoogleCalendarProvider(client_path=str(client_path), token_path=str(token_path))
    assert await asyncio.gather(provider._access_token(), provider._access_token()) == ["synthetic-access"] * 2
    assert len(requests) == 1
    assert json.loads(token_path.read_text())["refresh_token"] == "synthetic-refresh"
    assert stat.S_IMODE(token_path.stat().st_mode) == 0o600
    assert sorted(p.name for p in tmp_path.iterdir()) == ["client.json", "token.json"]


async def test_service_account_refresh_is_mocked(monkeypatch):
    from google.oauth2 import service_account

    credentials = SimpleNamespace(valid=False, token=None)

    def refresh(_request):
        credentials.valid = True
        credentials.token = "synthetic-service-token"

    credentials.refresh = Mock(side_effect=refresh)
    load = Mock(return_value=credentials)
    monkeypatch.setattr(service_account.Credentials, "from_service_account_file", load)
    provider = GoogleCalendarProvider(service_account_path="synthetic-service-account.json")
    assert await provider._access_token() == "synthetic-service-token"
    assert await provider._access_token() == "synthetic-service-token"
    credentials.refresh.assert_called_once()
    load.assert_called_once_with("synthetic-service-account.json", scopes=["https://www.googleapis.com/auth/calendar"])


async def test_google_crud_and_paginated_reads_use_shared_calendar(tmp_path, mock_http):
    token = tmp_path / "token.json"
    token.write_text(json.dumps({"access_token": "synthetic", "obtained_at": 9999999999, "expires_in": 3600}))
    provider = GoogleCalendarProvider(token_path=str(token), default_calendar_id="family@example.test")
    event_data = {"id": "event-1", "summary": "Family day", "start": {"date": "2026-12-20"}, "end": {"date": "2026-12-21"}}
    requests = []

    def handle(request):
        requests.append(request)
        assert request.headers["Authorization"] == "Bearer synthetic"
        assert "/calendars/family%40example.test/events" in str(request.url)
        if request.method == "POST":
            assert json.loads(request.content)["start"] == {"date": "2026-12-20"}
            return httpx.Response(200, json=event_data)
        if request.method == "PATCH":
            payload = json.loads(request.content)
            assert payload == {"summary": "Updated"}
            return httpx.Response(200, json={**event_data, **payload})
        if request.method == "DELETE":
            return httpx.Response(204)
        assert request.url.params["timeMin"] == "2026-12-20T00:00:00Z"
        if request.url.params.get("pageToken") == "next":
            return httpx.Response(200, json={"items": [event_data]})
        return httpx.Response(200, json={"items": [{"id": "cancelled", "status": "cancelled"}], "nextPageToken": "next"})

    mock_http(handle)
    service = CalendarService(providers={"google": provider})
    start, end = datetime(2026, 12, 20, tzinfo=UTC), datetime(2026, 12, 21, tzinfo=UTC)
    created = await service.create_event(title="Family day", start=start, end=end)
    assert created.provider == "google"
    assert created.metadata["all_day"] is True
    assert len(await service.list_events(start=start, end=end)) == 1
    modified = await service.modify_event(event_id=created.event_id, updates={"title": "Updated"})
    assert modified.title == "Updated"
    assert await service.delete_event(event_id=created.event_id)
    assert [r.method for r in requests] == ["POST", "GET", "GET", "PATCH", "DELETE"]
    with pytest.raises(ValueError, match="shared Google calendar"):
        await provider.create_event(CalendarEvent("", "other@example.test", "Wrong calendar", start, end))
    assert len(requests) == 5
