from __future__ import annotations

from types import SimpleNamespace

from connectors.discord.transport import normalize_discord_message


def test_transport_normalizes_only_gateway_fields() -> None:
    message = SimpleNamespace(
        id=123,
        channel=SimpleNamespace(id=456),
        author=SimpleNamespace(id=789),
        content="hello",
        guild=None,
        attachments=[object()],
        embeds=[],
        components=[],
    )
    normalized = normalize_discord_message(message)
    assert normalized.message_id == "123"
    assert normalized.channel_id == "456"
    assert normalized.author_id == 789
    assert normalized.is_direct_message
    assert normalized.has_attachments
