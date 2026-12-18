"""Offline regression tests for consolidated OpenCode turn telemetry."""
import asyncio

import pytest

from freyja.tools import opencode_runtime as runtime
from freyja.tools.models import ToolExecutionRequest


def user(created=200, id="msg_new"):
    return {"info": {"role": "user", "id": id, "time": {"created": created}}, "parts": []}


def assistant(created=100, completed=110, parent=None, parts=None):
    info = {"role": "assistant", "time": {"created": created}, "finish": "stop"}
    if completed:
        info["time"]["completed"] = completed
    if parent:
        info["parentID"] = parent
    return {"info": info, "parts": parts or []}


@pytest.fixture
def status(monkeypatch):
    monkeypatch.setattr(runtime, "_session_config", lambda alias: {"session": "ses_test"})

    def read(messages, state="busy"):
        def request(method, path, **kwargs):
            assert method == "GET"
            if path == "/session/ses_test":
                return {"directory": "/local/repo"}
            if path == "/session/status":
                assert kwargs["query"] == {"directory": "/local/repo"}
                return {"ses_test": {"type": state}}
            assert path == "/session/ses_test/message"
            return messages

        monkeypatch.setattr(runtime, "_request", request)
        return asyncio.run(runtime._opencode_status(ToolExecutionRequest(
            tool_name="opencode_status", arguments={"alias": "ses_test"}, actor="test",
        )))

    return read


@pytest.mark.parametrize("reverse", [False, True])
def test_old_completion_does_not_override_new_request(status, reverse):
    messages = [assistant(), user()]
    result = status(list(reversed(messages)) if reverse else messages)
    assert result["state"] == "busy"
    assert result["recent_action"] is None


def test_completion_time_does_not_identify_request(status):
    assert status([assistant(completed=300), user()])["state"] == "busy"


def test_parent_id_prevents_old_request_overriding_busy(status):
    assert status([user(), assistant(250, 300, parent="msg_old")])["state"] == "busy"


def test_matching_parent_resolves_equal_timestamps(status):
    assert status([user(), assistant(200, 300, parent="msg_new")])["state"] == "idle"


@pytest.mark.parametrize("created", [None, 200])
def test_ambiguous_timestamps_preserve_busy(status, created):
    assert status([user(), assistant(created, 300)])["state"] == "busy"


@pytest.mark.parametrize("messages", [
    [assistant()],
    [user(), assistant(250, 300)],
    [assistant(250, 300), user()],
])
def test_current_completion_still_corrects_stale_busy(status, messages):
    assert status(messages)["state"] == "idle"


def test_new_incomplete_response_preserves_busy(status):
    assert status([assistant(), user(), assistant(250, None)])["state"] == "busy"


PERMISSION = {"type": "tool", "tool": "bash", "state": {"status": "pending", "title": "approval required"}}


@pytest.mark.parametrize("messages", [
    [assistant(parts=[PERMISSION]), user()],
    [assistant(parts=[PERMISSION]), user(), assistant(250, None)],
    [user(), assistant(250, 300, parts=[PERMISSION])],
])
def test_old_permissions_do_not_block_current_turn(status, messages):
    assert status(messages)["waiting_for_input"] is False


def test_current_permission_is_reported(status):
    result = status([user(), assistant(250, None, parts=[PERMISSION])])
    assert result["waiting_for_input"] is True
    assert result["recent_action"]["tool"] == "bash"
