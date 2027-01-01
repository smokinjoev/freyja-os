from __future__ import annotations

import asyncio
import json
import os
import time
import tempfile
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

import httpx
from typing import Awaitable, Callable, Protocol

from freyja.calendar.models import CalendarEvent
from freyja.macagent import MacAgentClient, MacAgentOperationRequest

CommandRunner = Callable[[list[str], float], Awaitable[str]]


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
            # Create the temporary file private from the outset, then replace
            # atomically. A fixed .tmp name can collide across refreshers.
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.token_path.parent,
                prefix=self.token_path.name + ".", delete=False,
            ) as stream:
                temporary = Path(stream.name)
                try:
                    json.dump(token, stream, indent=2)
                    stream.write("\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                except BaseException:
                    temporary.unlink(missing_ok=True)
                    raise
            try:
                temporary.replace(self.token_path)
            finally:
                temporary.unlink(missing_ok=True)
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

    def _calendar_id(self, calendar_id: str) -> str:
        if not self.default_calendar_id:
            raise ValueError("A default Google calendar ID is required")
        if calendar_id in {"", "joe", "beth", "family", self.default_calendar_id}:
            return self.default_calendar_id
        raise ValueError("Only the configured shared Google calendar is supported")

    async def list_events(self, *, calendar_ids: list[str], start: datetime, end: datetime) -> list[CalendarEvent]:
        if self._memory is not None:
            return [replace(event, provider=self.name) for event in await self._memory.list_events(calendar_ids=calendar_ids, start=start, end=end)]
        ids = [self._calendar_id(value) for value in calendar_ids] or [self._calendar_id("")]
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
        calendar_id = self._calendar_id(event.calendar_id)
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


class AppleCalendarProvider:
    """Local Apple Calendar provider backed by EventKit.

    This provider is intended for Iris/MacAgent. It shells out to Swift so the
    Director can keep using the normal calendar service/tool boundary while
    macOS owns Apple account access and permission prompts.
    """

    name = "apple"

    def __init__(
        self,
        *,
        default_calendar_name: str = "iCloud::Family",
        calendar_aliases: dict[str, str] | None = None,
        timeout_seconds: float = 10.0,
        command: tuple[str, ...] = ("swift",),
        runner: CommandRunner | None = None,
    ) -> None:
        self.default_calendar_name = default_calendar_name
        self.calendar_aliases = calendar_aliases or {}
        self.timeout_seconds = timeout_seconds
        self.command = command
        self._runner = runner or _run_command

    async def list_events(
        self,
        *,
        calendar_ids: list[str],
        start: datetime,
        end: datetime,
    ) -> list[CalendarEvent]:
        payload = {
            "calendar_selectors": self._calendar_names(calendar_ids),
            "start": start.isoformat(),
            "end": end.isoformat(),
        }
        data = await self._call("list", payload)
        return [self._event_from_payload(item) for item in data.get("events", [])]

    async def create_event(self, event: CalendarEvent) -> CalendarEvent:
        payload = {
            "calendar_selector": self._calendar_name(event.calendar_id),
            "title": event.title,
            "start": event.start.isoformat(),
            "end": event.end.isoformat(),
            "attendee_ids": list(event.attendee_ids),
            "location": event.location,
            "description": event.description,
        }
        data = await self._call("create", payload)
        return self._event_from_payload(data["event"])

    async def modify_event(self, event_id: str, updates: dict) -> CalendarEvent | None:
        payload = {"event_id": event_id, "updates": _serialize_updates(updates)}
        data = await self._call("modify", payload)
        event = data.get("event")
        return self._event_from_payload(event) if event else None

    async def delete_event(self, event_id: str) -> bool:
        data = await self._call("delete", {"event_id": event_id})
        return bool(data.get("deleted"))

    async def _call(self, operation: str, payload: dict) -> dict:
        args = [
            *self.command,
            "-e",
            _SWIFT_SCRIPT,
            operation,
            json.dumps(payload, separators=(",", ":")),
        ]
        output = await self._runner(args, self.timeout_seconds)
        try:
            data = json.loads(output)
        except json.JSONDecodeError as exc:
            raise RuntimeError("Apple Calendar bridge returned invalid JSON") from exc
        if data.get("ok") is not True:
            message = str(data.get("error") or "Apple Calendar bridge failed")
            raise RuntimeError(message)
        return data

    def _calendar_names(self, calendar_ids: list[str]) -> list[str]:
        names = [self._calendar_name(calendar_id) for calendar_id in calendar_ids]
        if not names:
            names = [self.default_calendar_name]
        return list(dict.fromkeys(names))

    def _calendar_name(self, calendar_id: str | None) -> str:
        if not calendar_id:
            return self.default_calendar_name
        return self.calendar_aliases.get(calendar_id, calendar_id)

    def _event_from_payload(self, payload: dict) -> CalendarEvent:
        return CalendarEvent(
            event_id=str(payload.get("event_id") or ""),
            calendar_id=str(payload.get("calendar_id") or self.default_calendar_name),
            title=str(payload.get("title") or ""),
            start=datetime.fromisoformat(str(payload["start"]).replace("Z", "+00:00")),
            end=datetime.fromisoformat(str(payload["end"]).replace("Z", "+00:00")),
            attendee_ids=tuple(str(item) for item in payload.get("attendee_ids", [])),
            location=payload.get("location"),
            description=payload.get("description"),
            provider=self.name,
            metadata=dict(payload.get("metadata") or {}),
        )


class MacAgentAppleCalendarProvider:
    """Apple Calendar provider that calls Iris MacAgent through Atlas policy.

    Tool authorization still happens before CalendarService invokes this
    provider. The MacAgent envelope carries Director authorization metadata so
    Iris can reject unauthenticated or non-Director requests without becoming
    the authorization authority.
    """

    name = "apple"

    def __init__(
        self,
        *,
        default_calendar_name: str = "iCloud::Family",
        calendar_aliases: dict[str, str] | None = None,
        timeout_seconds: float | None = None,
        client: MacAgentClient | None = None,
    ) -> None:
        self.default_calendar_name = default_calendar_name
        self.calendar_aliases = calendar_aliases or {}
        self._client = client or MacAgentClient(timeout_seconds=timeout_seconds)

    async def list_events(
        self,
        *,
        calendar_ids: list[str],
        start: datetime,
        end: datetime,
    ) -> list[CalendarEvent]:
        output = await self._invoke(
            capability="apple.calendar.read",
            operation="list_events",
            arguments={
                "calendar_selectors": self._calendar_names(calendar_ids),
                "start": start.isoformat(),
                "end": end.isoformat(),
            },
            required_permission="household:calendar.read",
        )
        return [self._event_from_payload(item) for item in output.get("events", [])]

    async def create_event(self, event: CalendarEvent) -> CalendarEvent:
        output = await self._invoke(
            capability="apple.calendar.write",
            operation="create_event",
            arguments={
                "calendar_selector": self._calendar_name(event.calendar_id),
                "title": event.title,
                "start": event.start.isoformat(),
                "end": event.end.isoformat(),
                "attendee_ids": list(event.attendee_ids),
                "location": event.location,
                "description": event.description,
            },
            required_permission="household:calendar.write",
            approval_granted=True,
        )
        return self._event_from_payload(output["event"])

    async def modify_event(self, event_id: str, updates: dict) -> CalendarEvent | None:
        output = await self._invoke(
            capability="apple.calendar.write",
            operation="modify_event",
            arguments={"event_id": event_id, "updates": _serialize_updates(updates)},
            required_permission="household:calendar.write",
            approval_granted=True,
        )
        event = output.get("event")
        return self._event_from_payload(event) if event else None

    async def delete_event(self, event_id: str) -> bool:
        output = await self._invoke(
            capability="apple.calendar.write",
            operation="delete_event",
            arguments={"event_id": event_id},
            required_permission="household:calendar.write",
            approval_granted=True,
        )
        return bool(output.get("deleted"))

    async def _invoke(
        self,
        *,
        capability: str,
        operation: str,
        arguments: dict,
        required_permission: str,
        approval_granted: bool = False,
    ) -> dict:
        result = await self._client.invoke(
            MacAgentOperationRequest(
                capability=capability,
                operation=operation,
                arguments=arguments,
                request_id=f"calendar-{operation}",
                actor="atlas_director",
                director_authorized=True,
                required_permission=required_permission,
                approval_granted=approval_granted,
            )
        )
        if not result.ok:
            raise RuntimeError(result.error or "MacAgent Apple Calendar operation failed")
        return result.output

    def _calendar_names(self, calendar_ids: list[str]) -> list[str]:
        names = [self._calendar_name(calendar_id) for calendar_id in calendar_ids]
        if not names:
            names = [self.default_calendar_name]
        return list(dict.fromkeys(names))

    def _calendar_name(self, calendar_id: str | None) -> str:
        if not calendar_id:
            return self.default_calendar_name
        return self.calendar_aliases.get(calendar_id, calendar_id)

    def _event_from_payload(self, payload: dict) -> CalendarEvent:
        return CalendarEvent(
            event_id=str(payload.get("event_id") or ""),
            calendar_id=str(payload.get("calendar_id") or self.default_calendar_name),
            title=str(payload.get("title") or ""),
            start=datetime.fromisoformat(str(payload["start"]).replace("Z", "+00:00")),
            end=datetime.fromisoformat(str(payload["end"]).replace("Z", "+00:00")),
            attendee_ids=tuple(str(item) for item in payload.get("attendee_ids", [])),
            location=payload.get("location"),
            description=payload.get("description"),
            provider=self.name,
            metadata=dict(payload.get("metadata") or {}),
        )


async def _run_command(args: list[str], timeout_seconds: float) -> str:
    process = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout_seconds)
    except asyncio.TimeoutError:
        process.kill()
        await process.communicate()
        raise RuntimeError("Apple Calendar bridge timed out")
    if process.returncode != 0:
        detail = stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(detail or "Apple Calendar bridge command failed")
    return stdout.decode("utf-8", errors="replace").strip()


def _serialize_updates(updates: dict) -> dict:
    serialized = dict(updates)
    for key in ("start", "end"):
        value = serialized.get(key)
        if isinstance(value, datetime):
            serialized[key] = value.isoformat()
    return serialized


_SWIFT_SCRIPT = r"""
import EventKit
import Foundation

func emit(_ value: [String: Any]) {
    let data = try! JSONSerialization.data(withJSONObject: value, options: [.sortedKeys])
    print(String(data: data, encoding: .utf8)!)
}

func fail(_ message: String) -> Never {
    emit(["ok": false, "error": message])
    exit(0)
}

let args = CommandLine.arguments
guard args.count >= 3 else {
    fail("Missing operation or payload")
}

let operation = args[1]
guard
    let payloadData = args[2].data(using: .utf8),
    let payload = try JSONSerialization.jsonObject(with: payloadData) as? [String: Any]
else {
    fail("Invalid payload JSON")
}

let store = EKEventStore()
let status = EKEventStore.authorizationStatus(for: .event)
guard status == .fullAccess || status == .writeOnly || status == .authorized else {
    fail("Calendar access is not authorized")
}

func parseDate(_ value: Any?) -> Date {
    guard let text = value as? String else {
        fail("Missing date")
    }
    let formatter = ISO8601DateFormatter()
    formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    if let date = formatter.date(from: text) {
        return date
    }
    formatter.formatOptions = [.withInternetDateTime]
    if let date = formatter.date(from: text) {
        return date
    }
    fail("Invalid date: \(text)")
}

func selectorMatches(_ selector: String, calendar: EKCalendar) -> Bool {
    if selector == calendar.title || selector == calendar.calendarIdentifier {
        return true
    }
    let sourceQualified = "\(calendar.source.title)::\(calendar.title)"
    return selector == sourceQualified
}

func calendarForSelector(_ selector: String) -> EKCalendar {
    let matches = store.calendars(for: .event).filter { selectorMatches(selector, calendar: $0) }
    guard let calendar = matches.first else {
        fail("Calendar not found: \(selector)")
    }
    if matches.count > 1 && !selector.contains("::") {
        fail("Calendar selector is ambiguous: \(selector)")
    }
    return calendar
}

func eventObject(_ event: EKEvent, calendar: EKCalendar) -> [String: Any] {
    let formatter = ISO8601DateFormatter()
    formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    return [
        "event_id": event.eventIdentifier ?? "",
        "calendar_id": "\(calendar.source.title)::\(calendar.title)",
        "title": event.title ?? "",
        "start": formatter.string(from: event.startDate),
        "end": formatter.string(from: event.endDate),
        "location": event.location as Any,
        "description": event.notes as Any,
        "attendee_ids": [],
        "metadata": [
            "apple_calendar_id": calendar.calendarIdentifier,
            "apple_calendar_title": calendar.title,
            "apple_calendar_source": calendar.source.title
        ]
    ]
}

func findEvent(_ eventId: String) -> EKEvent? {
    if let event = store.event(withIdentifier: eventId) {
        return event
    }
    let start = Calendar.current.date(byAdding: .year, value: -1, to: Date())!
    let end = Calendar.current.date(byAdding: .year, value: 2, to: Date())!
    let predicate = store.predicateForEvents(withStart: start, end: end, calendars: nil)
    return store.events(matching: predicate).first { $0.eventIdentifier == eventId }
}

switch operation {
case "list":
    let selectors = payload["calendar_selectors"] as? [String] ?? []
    let calendars = selectors.map { calendarForSelector($0) }
    let start = parseDate(payload["start"])
    let end = parseDate(payload["end"])
    let predicate = store.predicateForEvents(withStart: start, end: end, calendars: calendars)
    let events = store.events(matching: predicate)
        .sorted { $0.startDate < $1.startDate }
        .map { eventObject($0, calendar: $0.calendar) }
    emit(["ok": true, "events": events])

case "create":
    guard let selector = payload["calendar_selector"] as? String else {
        fail("Missing calendar selector")
    }
    let calendar = calendarForSelector(selector)
    let event = EKEvent(eventStore: store)
    event.calendar = calendar
    event.title = payload["title"] as? String ?? "Untitled"
    event.startDate = parseDate(payload["start"])
    event.endDate = parseDate(payload["end"])
    event.location = payload["location"] as? String
    event.notes = payload["description"] as? String
    do {
        try store.save(event, span: .thisEvent, commit: true)
    } catch {
        fail("Failed to save event: \(error)")
    }
    emit(["ok": true, "event": eventObject(event, calendar: calendar)])

case "modify":
    guard
        let eventId = payload["event_id"] as? String,
        let updates = payload["updates"] as? [String: Any]
    else {
        fail("Missing event id or updates")
    }
    guard let event = findEvent(eventId) else {
        emit(["ok": true, "event": NSNull()])
        exit(0)
    }
    if let title = updates["title"] as? String {
        event.title = title
    }
    if updates.keys.contains("start") {
        event.startDate = parseDate(updates["start"])
    }
    if updates.keys.contains("end") {
        event.endDate = parseDate(updates["end"])
    }
    if updates.keys.contains("location") {
        event.location = updates["location"] as? String
    }
    if updates.keys.contains("description") {
        event.notes = updates["description"] as? String
    }
    do {
        try store.save(event, span: .thisEvent, commit: true)
    } catch {
        fail("Failed to modify event: \(error)")
    }
    emit(["ok": true, "event": eventObject(event, calendar: event.calendar)])

case "delete":
    guard let eventId = payload["event_id"] as? String else {
        fail("Missing event id")
    }
    guard let event = findEvent(eventId) else {
        emit(["ok": true, "deleted": false])
        exit(0)
    }
    do {
        try store.remove(event, span: .thisEvent, commit: true)
    } catch {
        fail("Failed to delete event: \(error)")
    }
    emit(["ok": true, "deleted": true])

default:
    fail("Unsupported operation: \(operation)")
}
"""
