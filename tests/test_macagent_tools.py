from __future__ import annotations

import pytest

from freyja.macagent import MacAgentHealth, MacAgentOperationResult
from freyja.tools.builtin import register_builtin_tools
from freyja.tools.models import ToolExecutionRequest
from freyja.tools.registry import ToolRegistry


@pytest.fixture
def registry() -> ToolRegistry:
    tool_registry = ToolRegistry(audit_enabled=False)
    register_builtin_tools(tool_registry)
    return tool_registry


def test_builtin_registry_exposes_macagent_read_tools(registry: ToolRegistry) -> None:
    assert registry.get_tool("macagent_health") is not None
    assert registry.get_tool("apple_contacts_list") is not None
    assert registry.get_tool("apple_messages_recent") is not None
    assert registry.get_tool("apple_messages_send") is not None
    assert registry.get_tool("apple_mailbox_counts") is not None
    assert registry.get_tool("apple_music_current_track") is not None
    assert registry.get_tool("apple_music_play_query") is not None
    assert registry.get_tool("apple_browser_front_tab") is not None
    assert registry.get_tool("apple_shortcuts_run") is not None


@pytest.mark.asyncio
async def test_macagent_health_tool_uses_client(registry: ToolRegistry, monkeypatch: pytest.MonkeyPatch) -> None:
    class Client:
        async def health(self) -> MacAgentHealth:
            return MacAgentHealth(
                enabled=True,
                reachable=True,
                authenticated=True,
                host="iris",
                capabilities=["apple.messages.read", "apple.contacts.read"],
            )

    monkeypatch.setattr("freyja.tools.builtin.MacAgentClient", Client)

    result = await registry.execute(
        ToolExecutionRequest(
            tool_name="macagent_health",
            metadata={"director_authorized": True, "person": {"person_id": "joe"}},
        )
    )

    assert result.success is True
    assert result.output["reachable"] is True
    assert "apple.contacts.read" in result.output["capabilities"]


@pytest.mark.asyncio
async def test_apple_contacts_tool_invokes_macagent_envelope(
    registry: ToolRegistry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = {}

    class Client:
        async def invoke(self, request):
            captured["request"] = request
            return MacAgentOperationResult(
                ok=True,
                capability="apple.contacts.read",
                operation="list_contacts",
                output={"contacts": [{"person_id": "joe"}]},
            )

    monkeypatch.setattr("freyja.tools.builtin.MacAgentClient", Client)

    result = await registry.execute(
        ToolExecutionRequest(
            tool_name="apple_contacts_list",
            arguments={"limit": 5},
            metadata={"director_authorized": True, "person": {"person_id": "joe"}},
        )
    )

    assert result.success is True
    assert result.output["contacts"][0]["person_id"] == "joe"
    assert captured["request"].director_authorized is True
    assert captured["request"].capability == "apple.contacts.read"
    assert captured["request"].operation == "list_contacts"
    assert captured["request"].arguments == {"include_identifiers": False, "limit": 5}


@pytest.mark.asyncio
async def test_apple_messages_recent_tool_invokes_macagent_envelope(
    registry: ToolRegistry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = {}

    class Client:
        async def invoke(self, request):
            captured["request"] = request
            return MacAgentOperationResult(
                ok=True,
                capability="apple.messages.read",
                operation="recent_messages",
                output={"messages": [{"message_id": "m1"}]},
            )

    monkeypatch.setattr("freyja.tools.builtin.MacAgentClient", Client)

    result = await registry.execute(
        ToolExecutionRequest(
            tool_name="apple_messages_recent",
            arguments={"limit": 3},
            metadata={"director_authorized": True, "person": {"person_id": "joe"}},
        )
    )

    assert result.success is True
    assert result.output["messages"][0]["message_id"] == "m1"
    assert captured["request"].director_authorized is True
    assert captured["request"].capability == "apple.messages.read"
    assert captured["request"].operation == "recent_messages"
    assert captured["request"].arguments == {"limit": 3}


@pytest.mark.asyncio
async def test_apple_messages_send_requires_explicit_approval(
    registry: ToolRegistry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invoked = False

    class Client:
        async def invoke(self, request):
            nonlocal invoked
            invoked = True
            return MacAgentOperationResult(ok=True, capability="apple.messages.send", operation="send_reply")

    monkeypatch.setattr("freyja.tools.builtin.MacAgentClient", Client)

    result = await registry.execute(
        ToolExecutionRequest(
            tool_name="apple_messages_send",
            arguments={"chat_id": 123, "text": "hello"},
            metadata={"director_authorized": True, "person": {"person_id": "joe"}},
        )
    )

    assert result.success is False
    assert result.error_code == "authorization_denied"
    assert invoked is False


@pytest.mark.asyncio
async def test_apple_messages_send_invokes_macagent_after_approval(
    registry: ToolRegistry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = {}

    class Client:
        async def invoke(self, request):
            captured["request"] = request
            return MacAgentOperationResult(
                ok=True,
                capability="apple.messages.send",
                operation="send_reply",
                output={"sent": True, "chat_id": 123},
            )

    monkeypatch.setattr("freyja.tools.builtin.MacAgentClient", Client)

    result = await registry.execute(
        ToolExecutionRequest(
            tool_name="apple_messages_send",
            arguments={"chat_id": 123, "text": "hello"},
            metadata={"director_authorized": True, "approval_granted": True, "person": {"person_id": "joe"}},
        )
    )

    assert result.success is True
    assert result.output == {"sent": True, "chat_id": 123}
    assert captured["request"].approval_granted is True
    assert captured["request"].capability == "apple.messages.send"
    assert captured["request"].arguments == {"chat_id": 123, "text": "hello"}


@pytest.mark.asyncio
async def test_apple_mailbox_counts_invokes_macagent_envelope(
    registry: ToolRegistry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = {}

    class Client:
        async def invoke(self, request):
            captured["request"] = request
            return MacAgentOperationResult(
                ok=True,
                capability="apple.mail.read",
                operation="mailbox_counts",
                output={"mailbox": "INBOX", "unread_count": 2, "message_count": 10},
            )

    monkeypatch.setattr("freyja.tools.builtin.MacAgentClient", Client)

    result = await registry.execute(
        ToolExecutionRequest(
            tool_name="apple_mailbox_counts",
            metadata={"director_authorized": True, "person": {"person_id": "joe"}},
        )
    )

    assert result.success is True
    assert result.output == {"mailbox": "INBOX", "unread_count": 2, "message_count": 10}
    assert captured["request"].director_authorized is True
    assert captured["request"].capability == "apple.mail.read"
    assert captured["request"].operation == "mailbox_counts"
    assert captured["request"].arguments == {}


@pytest.mark.asyncio
async def test_apple_mail_search_invokes_macagent_envelope(registry: ToolRegistry, monkeypatch: pytest.MonkeyPatch) -> None:
    captured = {}

    class Client:
        async def invoke(self, request):
            captured["request"] = request
            return MacAgentOperationResult(ok=True, capability="apple.mail.read", operation="search_messages", output={"messages": []})

    monkeypatch.setattr("freyja.tools.builtin.MacAgentClient", Client)
    result = await registry.execute(ToolExecutionRequest(tool_name="apple_mail_search", arguments={"query": "dentist", "limit": 3}, metadata={"director_authorized": True}))
    assert result.success is True
    assert captured["request"].operation == "search_messages"
    assert captured["request"].arguments == {"query": "dentist", "limit": 3}


@pytest.mark.asyncio
async def test_apple_music_current_track_invokes_macagent_envelope(
    registry: ToolRegistry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = {}

    class Client:
        async def invoke(self, request):
            captured["request"] = request
            return MacAgentOperationResult(
                ok=True,
                capability="apple.music.read",
                operation="current_track",
                output={"player_state": "playing", "track": "Song", "artist": "Artist", "album": "Album"},
            )

    monkeypatch.setattr("freyja.tools.builtin.MacAgentClient", Client)

    result = await registry.execute(
        ToolExecutionRequest(
            tool_name="apple_music_current_track",
            metadata={"director_authorized": True, "person": {"person_id": "joe"}},
        )
    )

    assert result.success is True
    assert result.output["track"] == "Song"
    assert captured["request"].director_authorized is True
    assert captured["request"].capability == "apple.music.read"
    assert captured["request"].operation == "current_track"
    assert captured["request"].arguments == {}


@pytest.mark.asyncio
async def test_apple_music_play_query_requires_explicit_approval(
    registry: ToolRegistry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invoked = False

    class Client:
        async def invoke(self, request):
            nonlocal invoked
            invoked = True
            return MacAgentOperationResult(ok=True, capability="apple.music.write", operation="play_query")

    monkeypatch.setattr("freyja.tools.builtin.MacAgentClient", Client)

    result = await registry.execute(
        ToolExecutionRequest(
            tool_name="apple_music_play_query",
            arguments={"query": "jazz", "destination": "HomePod", "url": "https://music.apple.com/test"},
            metadata={"director_authorized": True, "person": {"person_id": "joe"}},
        )
    )

    assert result.success is False
    assert result.error_code == "authorization_denied"
    assert invoked is False


@pytest.mark.asyncio
async def test_apple_music_play_query_invokes_macagent_after_approval(
    registry: ToolRegistry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = {}

    class Client:
        async def invoke(self, request):
            captured["request"] = request
            return MacAgentOperationResult(
                ok=True,
                capability="apple.music.write",
                operation="play_query",
                output={"player_state": "playing", "track": "Song", "artist": "Artist", "destination": "HomePod"},
            )

    monkeypatch.setattr("freyja.tools.builtin.MacAgentClient", Client)

    result = await registry.execute(
        ToolExecutionRequest(
            tool_name="apple_music_play_query",
            arguments={"query": "jazz", "destination": "HomePod"},
            metadata={"director_authorized": True, "approval_granted": True, "person": {"person_id": "joe"}},
        )
    )

    assert result.success is True
    assert result.output["track"] == "Song"
    assert captured["request"].approval_granted is True
    assert captured["request"].capability == "apple.music.write"
    assert captured["request"].operation == "play_query"
    assert captured["request"].arguments == {
        "query": "jazz",
        "destination": "HomePod",
        "url": "",
    }


@pytest.mark.asyncio
async def test_apple_browser_front_tab_invokes_macagent_envelope(
    registry: ToolRegistry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = {}

    class Client:
        async def invoke(self, request):
            captured["request"] = request
            return MacAgentOperationResult(
                ok=True,
                capability="apple.browser.read",
                operation="front_tab",
                output={"browser": "Safari", "title": "Example", "url": "https://example.invalid"},
            )

    monkeypatch.setattr("freyja.tools.builtin.MacAgentClient", Client)

    result = await registry.execute(
        ToolExecutionRequest(
            tool_name="apple_browser_front_tab",
            metadata={"director_authorized": True, "person": {"person_id": "joe"}},
        )
    )

    assert result.success is True
    assert result.output["url"] == "https://example.invalid"
    assert captured["request"].director_authorized is True
    assert captured["request"].capability == "apple.browser.read"
    assert captured["request"].operation == "front_tab"
    assert captured["request"].arguments == {}


@pytest.mark.asyncio
async def test_apple_shortcuts_run_requires_explicit_approval(
    registry: ToolRegistry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invoked = False

    class Client:
        async def invoke(self, request):
            nonlocal invoked
            invoked = True
            return MacAgentOperationResult(ok=True, capability="apple.shortcuts.run", operation="run_shortcut")

    monkeypatch.setattr("freyja.tools.builtin.MacAgentClient", Client)

    result = await registry.execute(
        ToolExecutionRequest(
            tool_name="apple_shortcuts_run",
            arguments={"name": "Test Shortcut"},
            metadata={"director_authorized": True, "person": {"person_id": "joe"}},
        )
    )

    assert result.success is False
    assert result.error_code == "authorization_denied"
    assert invoked is False


@pytest.mark.asyncio
async def test_apple_shortcuts_run_invokes_macagent_after_approval(
    registry: ToolRegistry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = {}

    class Client:
        async def invoke(self, request):
            captured["request"] = request
            return MacAgentOperationResult(
                ok=True,
                capability="apple.shortcuts.run",
                operation="run_shortcut",
                output={"stdout": "done", "shortcut": "Test Shortcut"},
            )

    monkeypatch.setattr("freyja.tools.builtin.MacAgentClient", Client)

    result = await registry.execute(
        ToolExecutionRequest(
            tool_name="apple_shortcuts_run",
            arguments={"name": "Test Shortcut", "input": "payload"},
            metadata={"director_authorized": True, "approval_granted": True, "person": {"person_id": "joe"}},
        )
    )

    assert result.success is True
    assert result.output == {"stdout": "done", "shortcut": "Test Shortcut"}
    assert captured["request"].approval_granted is True
    assert captured["request"].capability == "apple.shortcuts.run"
    assert captured["request"].arguments == {"name": "Test Shortcut", "input": "payload"}
