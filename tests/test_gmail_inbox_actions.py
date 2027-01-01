from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from connectors.gmail.actions import GmailInboxActionError, GmailInboxActions
from connectors.gmail.config import GmailSettings
from connectors.gmail.reminders import ReminderCandidate, ReminderStore
from freyja.tools import email_reminders
from freyja.tools.models import ToolExecutionRequest, ToolRiskLevel
from freyja.tools.registry import ToolRegistry


class FakeImap:
    def __init__(self):
        self.calls = []
        self.headers = {b"7": b"Message-ID: <target@example.com>\r\n\r\n"}
        self.fail = None
        self.store_data = [b"1 (UID 7 X-GM-LABELS (\\Spam))"]

    def login(self, username, password):
        self.calls.append(("login",))
        if self.fail == "login":
            raise RuntimeError("fake-password must not leak")
        return "OK", []

    def capability(self):
        self.calls.append(("capability",))
        return "OK", [b"IMAP4rev1" if self.fail == "capability" else b"IMAP4rev1 X-GM-EXT-1"]

    def select(self, folder, readonly):
        self.calls.append(("select", folder, readonly))
        return ("NO" if self.fail == "select" else "OK"), []

    def uid(self, command, *args):
        self.calls.append((command, *args))
        if command == self.fail:
            return "NO", [b"fake-password must not leak"]
        if command == "search":
            return "OK", [b" ".join(self.headers)]
        if command == "fetch":
            return "OK", [(b"1 (UID " + args[0] + b")", self.headers[args[0]]), b")"]
        if command == "store":
            return "OK", self.store_data
        raise AssertionError(f"Unexpected IMAP command {command}")

    def logout(self):
        self.calls.append(("logout",))


@pytest.fixture
def imap(monkeypatch):
    fake = FakeImap()
    monkeypatch.setattr("connectors.gmail.actions.imaplib.IMAP4_SSL", lambda *args, **kwargs: fake)
    return fake


def action():
    return GmailInboxActions(host="imap.example.com", port=993, username="owner@example.com", password="fake-password")


@pytest.mark.parametrize("message_id", ["target@example.com", "<target@example.com>"])
def test_only_exact_uid_gets_spam_label(imap, message_id):
    # HEADER search is not exact: same subject, sender and thread cannot select
    # another UID; a substring or case-insensitive match must be discarded.
    imap.headers[b"8"] = b"Message-ID: <prefix-target@example.com>\r\n\r\n"
    imap.headers[b"9"] = b"Message-ID: <TARGET@example.com>\r\n\r\n"
    action().mark_junk(message_id)
    assert ("search", None, "HEADER", "Message-ID", '"<target@example.com>"') in imap.calls
    assert [call for call in imap.calls if call[0] == "store"] == [("store", b"7", "+X-GM-LABELS", r"(\Spam)")]
    assert all(call[0] in {"login", "capability", "select", "search", "fetch", "store", "logout"} for call in imap.calls)
    assert all(call[2] == "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])" for call in imap.calls if call[0] == "fetch")
    assert ("select", "INBOX", False) in imap.calls
    assert imap.calls[-1] == ("logout",)


@pytest.mark.parametrize("headers", [
    {},
    {b"7": b"Message-ID: <other@example.com>\r\n\r\n"},
    {b"7": b"Message-ID: <target@example.com>\r\nMessage-ID: <other@example.com>\r\n\r\n"},
    {b"7": b"Subject: missing ID\r\n\r\n"},
    {b"7": b"Message-ID: <target@example.com>\r\n\r\n", b"8": b"Message-ID: <target@example.com>\r\n\r\n"},
])
def test_missing_nonexact_or_duplicate_ids_never_write(imap, headers):
    imap.headers = headers
    with pytest.raises(GmailInboxActionError):
        action().mark_junk("target@example.com")
    assert not any(call[0] == "store" for call in imap.calls)
    assert imap.calls[-1] == ("logout",)


@pytest.mark.parametrize("message_id", ["", "1234", "gmail-uid:7", "a@b\r\nUID STORE 1:*", '<a@b>" ALL', "<a@b", "a@b>", "<a@@b>"])
def test_invalid_ids_rejected_before_connect(imap, message_id):
    with pytest.raises(GmailInboxActionError):
        action().mark_junk(message_id)
    assert imap.calls == []


@pytest.mark.parametrize("stage", ["login", "capability", "select", "search", "fetch", "store"])
def test_imap_failures_are_sanitized_and_logout(imap, stage):
    imap.fail = stage
    with pytest.raises(GmailInboxActionError) as error:
        action().mark_junk("target@example.com")
    assert "fake-password" not in str(error.value)
    assert imap.calls[-1] == ("logout",)
    if stage != "store":
        assert not any(call[0] == "store" for call in imap.calls)


@pytest.mark.parametrize("data", [[], [None], [b"1 (UID 7 X-GM-LABELS (\\Inbox))"], [b"1 (UID 8 X-GM-LABELS (\\Spam))"]])
def test_store_ok_without_matching_spam_confirmation_is_not_success(imap, data):
    imap.store_data = data
    with pytest.raises(GmailInboxActionError, match="unconfirmed"):
        action().mark_junk("target@example.com")


def test_missing_credentials_do_not_connect(imap):
    with pytest.raises(GmailInboxActionError, match="not configured"):
        GmailInboxActions(host="imap.example.com", port=993, username="", password="").mark_junk("target@example.com")
    assert imap.calls == []


@pytest.fixture
def tool_setup(tmp_path, monkeypatch):
    settings = GmailSettings(_env_file=None, gmail_inbox_owner="joe", gmail_inbox_actions_enabled=True,
                             gmail_reminder_store_path=str(tmp_path / "reminders.sqlite3"),
                             gmail_imap_username="owner@example.com", gmail_imap_app_password="fake-password")
    monkeypatch.setattr(email_reminders, "gmail_settings", settings)
    now = datetime(2026, 11, 4, tzinfo=UTC)
    candidate = ReminderCandidate("candidate-1", "target@example.com", "same-thread", "same@example.com",
                                  "Same subject", "Summary", now, now, "Evidence")
    store = ReminderStore(settings.gmail_reminder_store_path)
    store.add(candidate)
    # A different message in the same thread, and a second reminder on the exact
    # same message, must both survive the one-candidate action.
    store.add(replace(candidate, candidate_id="candidate-2", message_id="other@example.com"))
    store.add(replace(candidate, candidate_id="candidate-3", evidence="Another deadline"))
    registry = ToolRegistry(audit_enabled=False)
    email_reminders.register_email_reminder_tools(registry)
    return settings, store, registry


def request(candidate_id="candidate-1", person="joe", authorized=True):
    return ToolExecutionRequest(tool_name="email_reminder_mark_junk", arguments={"candidate_id": candidate_id},
                                metadata={"person": {"person_id": person}, "director_authorized": authorized})


async def test_owner_action_dismisses_only_exact_candidate_and_never_adds_rules(tool_setup, imap):
    _, store, registry = tool_setup
    definition = registry.get_tool("email_reminder_mark_junk")
    assert definition.risk_level == ToolRiskLevel.CONTROLLED_WRITE
    assert definition.required_permission == "personal:email.write"
    result = await registry.execute(request())
    assert result.success and result.output["moved"]
    assert {row["candidate_id"] for row in store.list_pending()} == {"candidate-2", "candidate-3"}
    assert store.list_suppressions() == []
    before_calls = list(imap.calls)
    retry = await registry.execute(request())
    assert not retry.output["moved"]
    assert imap.calls == before_calls


@pytest.mark.parametrize("person,enabled,authorized", [("beth", True, True), ("", True, True), ("joe", False, True), ("joe", True, False)])
async def test_owner_enablement_and_director_gates(tool_setup, imap, person, enabled, authorized):
    settings, store, registry = tool_setup
    settings.gmail_inbox_actions_enabled = enabled
    result = await registry.execute(request(person=person, authorized=authorized))
    assert not result.output.get("moved")
    assert len(store.list_pending()) == 3
    assert imap.calls == []


@pytest.mark.parametrize("candidate_id,status", [("candidate", "pending"), ("missing", "pending"), ("", "pending"),
                                                   ("candidate-1", "accepted"), ("candidate-1", "completed"), ("candidate-1", "dismissed")])
async def test_requires_exact_pending_candidate(tool_setup, imap, candidate_id, status):
    _, store, registry = tool_setup
    store.set_status("candidate-1", status)
    result = await registry.execute(request(candidate_id=candidate_id))
    assert not result.output.get("moved")
    assert imap.calls == []


@pytest.mark.parametrize("failure", ["search", "store", "unconfirmed"])
async def test_external_failure_keeps_reminder_pending(tool_setup, imap, failure):
    _, store, registry = tool_setup
    imap.fail = failure
    if failure == "unconfirmed":
        imap.store_data = []
    result = await registry.execute(request())
    assert not result.output["moved"]
    assert len(store.list_pending()) == 3
    assert store.list_suppressions() == []


def test_actions_disabled_by_default(monkeypatch):
    monkeypatch.delenv("GMAIL_INBOX_ACTIONS_ENABLED", raising=False)
    assert GmailSettings(_env_file=None).gmail_inbox_actions_enabled is False


@pytest.mark.parametrize("arguments", [{}, {"candidate_id": ["candidate-1", "candidate-2"]},
                                      {"candidate_id": "candidate-1", "message_id": "other@example.com"}])
async def test_tool_schema_prevents_direct_message_or_batch_targets(tool_setup, imap, arguments):
    _, store, registry = tool_setup
    call = request()
    call.arguments = arguments
    result = await registry.execute(call)
    assert not result.success
    assert result.error_code == "validation_error"
    assert imap.calls == []
    assert len(store.list_pending()) == 3


def test_director_receives_opt_in_and_imap_configuration():
    root = Path(__file__).resolve().parents[1]
    compose = yaml.safe_load((root / "deploy/compose/director/compose.yaml").read_text())
    env = compose["services"]["director"]["environment"]
    assert env["GMAIL_INBOX_ACTIONS_ENABLED"] == "${GMAIL_INBOX_ACTIONS_ENABLED:-false}"
    for key in ("GMAIL_IMAP_HOST", "GMAIL_IMAP_PORT", "GMAIL_IMAP_USERNAME", "GMAIL_IMAP_APP_PASSWORD"):
        assert env[key].startswith("${" + key)
    assert "GMAIL_INBOX_ACTIONS_ENABLED=false" in (root / "deploy/compose/director/.env.example").read_text().splitlines()
