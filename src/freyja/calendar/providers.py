from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

import httpx

from freyja.calendar.models import CalendarEvent


class CalendarProvider(Protocol):
    name: str

    async def list_events(
        self,
        *,
        calendar_ids: list[str],
        start: datetime,
        end: datetime,
    ) -> list[CalendarEvent]:
        ...

    async def create_event(self, event: CalendarEvent) -> CalendarEvent:
        ...

    async def modify_event(self, event_id: str, updates: dict) -> CalendarEvent | None:
        ...

    async def delete_event(self, event_id: str) -> bool:
        ...


class InMemoryCalendarProvider:
    name = "memory"

    def __init__(self, events: list[CalendarEvent] | None = None) -> None:
        self._events: dict[str, CalendarEvent] = {
            event.event_id: replace(event, provider=self.name) for event in events or []
        }

    async def list_events(
        self,
        *,
        calendar_ids: list[str],
        start: datetime,
        end: datetime,
    ) -> list[CalendarEvent]:
        calendar_set = set(calendar_ids)
        return sorted(
            (
                event
                for event in self._events.values()
                if event.calendar_id in calendar_set and event.start < end and start < event.end
            ),
            key=lambda event: (event.start, event.end, event.title),
        )

    async def create_event(self, event: CalendarEvent) -> CalendarEvent:
        event_id = event.event_id or str(uuid.uuid4())
        stored = replace(event, event_id=event_id, provider=self.name)
        self._events[event_id] = stored
        return stored

    async def modify_event(self, event_id: str, updates: dict) -> CalendarEvent | None:
        event = self._events.get(event_id)
        if event is None:
            return None
        allowed = {key: value for key, value in updates.items() if key in CalendarEvent.__dataclass_fields__}
        updated = replace(event, **allowed)
        self._events[event_id] = updated
        return updated

    async def delete_event(self, event_id: str) -> bool:
        return self._events.pop(event_id, None) is not None


class GoogleCalendarProvider:
    """Persistent Google Calendar provider using OAuth refresh tokens."""

    name = "google"

    def __init__(
        self,
        events: list[CalendarEvent] | None = None,
        *,
        client_path: str = "",
        token_path: str = "",
        service_account_path: str = "",
        default_calendar_id: str = "",
    ) -> None:
        self._memory = InMemoryCalendarProvider(events) if events is not None else None
        self.client_path = Path(client_path)
        self.token_path = Path(token_path)
        self.service_account_path = Path(service_account_path) if service_account_path else None
        self.default_calendar_id = default_calendar_id
        self._refresh_lock = asyncio.Lock()
        self._service_credentials = None

    async def _access_token(self) -> str:
        async with self._refresh_lock:
            if self.service_account_path is not None:
                from google.auth.transport.requests import Request
                from google.oauth2 import service_account

                if self._service_credentials is None:
                    self._service_credentials = service_account.Credentials.from_service_account_file(
                        str(self.service_account_path),
                        scopes=["https://www.googleapis.com/auth/calendar"],
                    )
                if not self._service_credentials.valid:
                    await asyncio.to_thread(self._service_credentials.refresh, Request())
                return str(self._service_credentials.token)
            token = json.loads(self.token_path.read_text(encoding="utf-8"))
            if token.get("access_token") and int(token.get("obtained_at", 0)) + int(token.get("expires_in", 0)) - 120 > time.time():
                return str(token["access_token"])
            client = json.loads(self.client_path.read_text(encoding="utf-8"))["installed"]
            async with httpx.AsyncClient(timeout=30) as http:
                response = await http.post("https://oauth2.googleapis.com/token", data={
                    "client_id": client["client_id"],
                    "client_secret": client["client_secret"],
                    "refresh_token": token["refresh_token"],
                    "grant_type": "refresh_token",
                })
                response.raise_for_status()
            refreshed = response.json()
            token.update(refreshed)
            token["obtained_at"] = int(time.time())
            temporary = self.token_path.with_suffix(self.token_path.suffix + ".tmp")
            temporary.write_text(json.dumps(token, indent=2) + "\n", encoding="utf-8")
            os.chmod(temporary, 0o600)
            temporary.replace(self.token_path)
            return str(token["access_token"])

    async def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        access_token = await self._access_token()
        async with httpx.AsyncClient(timeout=30) as http:
            response = await http.request(
                method,
                "https://www.googleapis.com/calendar/v3" + path,
                headers={"Authorization": f"Bearer {access_token}"},
                **kwargs,
            )
            response.raise_for_status()
            return response

    async def list_events(self, *, calendar_ids: list[str], start: datetime, end: datetime) -> list[CalendarEvent]:
        if self._memory is not None:
            return [replace(event, provider=self.name) for event in await self._memory.list_events(calendar_ids=calendar_ids, start=start, end=end)]
        ids = calendar_ids if self.default_calendar_id in calendar_ids else [self.default_calendar_id]
        events: list[CalendarEvent] = []
        for calendar_id in dict.fromkeys(ids):
            page_token: str | None = None
            while True:
                params = {
                    "timeMin": _utc_iso(start), "timeMax": _utc_iso(end),
                    "singleEvents": "true", "orderBy": "startTime", "maxResults": "2500",
                }
                if page_token:
                    params["pageToken"] = page_token
                response = await self._request("GET", f"/calendars/{quote(calendar_id, safe='')}/events", params=params)
                body = response.json()
                events.extend(_event_from_google(item, calendar_id) for item in body.get("items", []) if item.get("status") != "cancelled")
                page_token = body.get("nextPageToken")
                if not page_token:
                    break
        return events

    async def create_event(self, event: CalendarEvent) -> CalendarEvent:
        if self._memory is not None:
            return replace(await self._memory.create_event(event), provider=self.name)
        calendar_id = event.calendar_id if "@" in event.calendar_id else self.default_calendar_id
        response = await self._request(
            "POST", f"/calendars/{quote(calendar_id, safe='')}/events",
            json=_event_to_google(event),
        )
        return _event_from_google(response.json(), calendar_id)

    async def modify_event(self, event_id: str, updates: dict) -> CalendarEvent | None:
        if self._memory is not None:
            event = await self._memory.modify_event(event_id, updates)
            return replace(event, provider=self.name) if event else None
        payload: dict = {}
        mapping = {"title": "summary", "description": "description", "location": "location"}
        for key, target in mapping.items():
            if key in updates:
                payload[target] = updates[key]
        for key in ("start", "end"):
            if key in updates:
                value = updates[key]
                if isinstance(value, str):
                    value = datetime.fromisoformat(value.replace("Z", "+00:00"))
                payload[key] = {"dateTime": value.isoformat()}
        response = await self._request(
            "PATCH", f"/calendars/{quote(self.default_calendar_id, safe='')}/events/{quote(event_id, safe='')}", json=payload,
        )
        return _event_from_google(response.json(), self.default_calendar_id)

    async def delete_event(self, event_id: str) -> bool:
        if self._memory is not None:
            return await self._memory.delete_event(event_id)
        await self._request("DELETE", f"/calendars/{quote(self.default_calendar_id, safe='')}/events/{quote(event_id, safe='')}")
        return True


def _utc_iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _event_time(value: dict) -> datetime:
    if "dateTime" in value:
        return datetime.fromisoformat(value["dateTime"].replace("Z", "+00:00"))
    return datetime.fromisoformat(value["date"]).replace(tzinfo=UTC)


def _event_from_google(item: dict, calendar_id: str) -> CalendarEvent:
    return CalendarEvent(
        event_id=item["id"], calendar_id=calendar_id, title=item.get("summary", "(untitled)"),
        start=_event_time(item["start"]), end=_event_time(item["end"]),
        attendee_ids=tuple(a.get("email", "") for a in item.get("attendees", []) if a.get("email")),
        location=item.get("location"), description=item.get("description"), provider="google",
        metadata={"html_link": item.get("htmlLink"), "all_day": "date" in item.get("start", {})},
    )


def _event_to_google(event: CalendarEvent) -> dict:
    all_day = bool(event.metadata.get("all_day")) or (
        event.start.time().replace(tzinfo=None).isoformat() == "00:00:00"
        and event.end.time().replace(tzinfo=None).isoformat() == "00:00:00"
        and event.end - event.start >= timedelta(days=1)
    )
    if all_day:
        start, end = {"date": event.start.date().isoformat()}, {"date": event.end.date().isoformat()}
    else:
        start, end = {"dateTime": event.start.isoformat()}, {"dateTime": event.end.isoformat()}
    return {key: value for key, value in {
        "summary": event.title, "start": start, "end": end,
        "location": event.location, "description": event.description,
    }.items() if value is not None}


class AppleCalendarProvider(InMemoryCalendarProvider):
    """Placeholder provider for a future local Apple Calendar bridge."""

    name = "apple"
