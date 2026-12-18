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


@pytest.mark.parametrize("direct_entry", [False, True])
def test_legacy_atlas_session_recovers_prompt_context(monkeypatch, direct_entry):
    entry = {"session": "ses_atlas", "base_url": "http://atlas.test", "username": "joe"}
    aliases = {runtime.ATLAS_DASHBOARD_ALIAS: entry}
    if direct_entry:
        aliases["ses_atlas"] = dict(entry)
    monkeypatch.setattr(runtime, "_load_aliases", lambda: aliases)
    assert runtime._session_prompt_alias("ses_atlas") == runtime.ATLAS_DASHBOARD_ALIAS
    assert runtime._session_prompt_alias("ses_unknown") == "ses_unknown"


def test_atlas_prompt_and_routing_survive_alias_replacement(tmp_path, monkeypatch):
    import json

    registry = tmp_path / "sessions.json"
    registry.write_text(json.dumps({runtime.ATLAS_DASHBOARD_ALIAS: {
        "session": "ses_old", "base_url": "http://atlas.test", "username": "joe",
        "password_file": "/test/password",
    }}))
    monkeypatch.setattr(runtime.settings, "opencode_session_registry_path", str(registry))
    submitted = []
    session_ids = iter(["ses_first", "ses_second"])

    def request(method, path, body=None, **kwargs):
        assert kwargs["base_url"] == "http://atlas.test"
        assert kwargs["password_file"] == "/test/password"
        if method == "POST" and path == "/session":
            return {"id": next(session_ids), "directory": runtime.ATLAS_DASHBOARD_DIRECTORY}
        if method == "POST" and path.endswith("/prompt_async"):
            submitted.append((path, body["parts"][0]["text"]))
            return {"ok": True}
        assert method == "GET" and path.startswith("/session/")
        return {"directory": runtime.ATLAS_DASHBOARD_DIRECTORY}

    monkeypatch.setattr(runtime, "_request", request)

    async def run():
        for _ in range(2):
            await runtime._opencode_start(ToolExecutionRequest(
                tool_name="opencode_start", actor="test", arguments={
                    "alias": runtime.ATLAS_DASHBOARD_ALIAS,
                    "directory": runtime.ATLAS_DASHBOARD_DIRECTORY,
                },
            ))
        for session in ("ses_old", "ses_first", "ses_second"):
            await runtime._opencode_send(ToolExecutionRequest(
                tool_name="opencode_send", actor="test",
                arguments={"alias": session, "prompt": "Inspect this repository."},
            ))

    asyncio.run(run())
    assert [path for path, _ in submitted] == [
        f"/session/{session}/prompt_async" for session in ("ses_old", "ses_first", "ses_second")
    ]
    for _, prompt in submitted:
        assert "this session runs on Atlas Linux" in prompt
        assert runtime.ATLAS_DASHBOARD_DIRECTORY in prompt
        assert runtime.PROMPT_GUARDRAILS not in prompt


def test_local_session_prompt_stays_local(monkeypatch):
    monkeypatch.setattr(runtime, "_load_aliases", lambda: {
        "ses_local": {"session": "ses_local", "prompt_alias": "coder"},
        runtime.ATLAS_DASHBOARD_ALIAS: {"session": "ses_other"},
    })
    prompt = runtime._guard_prompt("Inspect locally", alias=runtime._session_prompt_alias("ses_local"))
    assert runtime.PROMPT_GUARDRAILS in prompt
    assert "this session runs on Atlas Linux" not in prompt
