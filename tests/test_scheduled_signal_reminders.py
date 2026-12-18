from datetime import datetime, time, date
from zoneinfo import ZoneInfo
import pytest

from connectors.signal.scheduled_reminders import ScheduledReminder, ScheduledReminderNotifier, ScheduledReminderStore
from freyja.tools.models import ToolExecutionRequest
from freyja.tools.registry import ToolRegistry
from freyja.tools.scheduled_reminders import register_scheduled_reminder_tools


async def test_every_other_day_reminder_sends_once_per_due_day(tmp_path) -> None:
    store = ScheduledReminderStore(tmp_path / "reminders.sqlite3")
    store.upsert(ScheduledReminder("meds", "Time to take your meds.", date(2026, 10, 24), time(12, 30), 2))

    class Transport:
        def __init__(self): self.sent = []
        async def send(self, response): self.sent.append(response)

    transport = Transport()
    notifier = ScheduledReminderNotifier(store=store, transport=transport, recipient="+15551234567")
    eastern = ZoneInfo("America/New_York")

    assert await notifier.dispatch_due(datetime(2026, 10, 24, 12, 29, tzinfo=eastern)) == 0
    assert await notifier.dispatch_due(datetime(2026, 10, 24, 12, 30, tzinfo=eastern)) == 1
    assert await notifier.dispatch_due(datetime(2026, 10, 24, 13, 0, tzinfo=eastern)) == 0
    assert await notifier.dispatch_due(datetime(2026, 10, 25, 13, 0, tzinfo=eastern)) == 0
    assert await notifier.dispatch_due(datetime(2026, 10, 26, 12, 30, tzinfo=eastern)) == 1
    assert len(transport.sent) == 2


async def test_scheduled_reminder_tools_manage_persistent_schedule(tmp_path, monkeypatch) -> None:
    from freyja.tools import scheduled_reminders

    monkeypatch.setattr(scheduled_reminders.gmail_settings, "gmail_reminder_store_path", str(tmp_path / "reminders.sqlite3"))
    registry = ToolRegistry(audit_enabled=False)
    register_scheduled_reminder_tools(registry)

    created = await registry.execute(ToolExecutionRequest(
        tool_name="scheduled_reminder_create",
        arguments={
            "text": "Reminder: time to take your meds.",
            "start_date": "2026-10-24", "local_time": "12:30", "interval_days": 2,
        }, metadata={"director_authorized": True, "person": {"person_id": "joe"}},
    ))
    reminder_id = created.output["reminder"]["reminder_id"]
    listed = await registry.execute(ToolExecutionRequest(
        tool_name="scheduled_reminder_list", metadata={"director_authorized": True, "person": {"person_id": "joe"}},
    ))
    updated = await registry.execute(ToolExecutionRequest(
        tool_name="scheduled_reminder_update",
        arguments={"reminder_id": reminder_id, "local_time": "13:00"},
        metadata={"director_authorized": True, "person": {"person_id": "joe"}},
    ))
    stopped = await registry.execute(ToolExecutionRequest(
        tool_name="scheduled_reminder_stop", arguments={"reminder_id": reminder_id},
        metadata={"director_authorized": True, "person": {"person_id": "joe"}},
    ))

    assert created.output["created"] is True
    assert listed.output["count"] == 1
    assert updated.output["reminder"]["local_time"] == "13:00"
    assert stopped.output["stopped"] is True


@pytest.mark.parametrize("name,arguments", [
    ("scheduled_reminder_list", {}),
    ("scheduled_reminder_create", {"text": "Private", "start_date": "2026-12-18", "local_time": "12:00"}),
    ("scheduled_reminder_update", {"reminder_id": "private", "text": "Changed"}),
    ("scheduled_reminder_stop", {"reminder_id": "private"}),
])
async def test_other_person_cannot_access_recipient_reminders(name, arguments, tmp_path, monkeypatch):
    from freyja.tools import scheduled_reminders
    path = tmp_path / "private.sqlite3"
    monkeypatch.setattr(scheduled_reminders.gmail_settings, "gmail_reminder_store_path", str(path))
    monkeypatch.setattr(scheduled_reminders.gmail_settings, "gmail_inbox_owner", "joe")
    registry = ToolRegistry(audit_enabled=False)
    register_scheduled_reminder_tools(registry)
    result = await registry.execute(ToolExecutionRequest(
        tool_name=name, arguments=arguments,
        metadata={"director_authorized": True, "person": {"person_id": "beth"}},
    ))
    assert "limited to the inbox owner" in result.output["error"]
    assert not path.exists()
