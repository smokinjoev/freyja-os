from __future__ import annotations

import json

import httpx
import pytest

from connectors.discord.config import DiscordParentAgentSettings
from connectors.discord.gateway import DiscordParentAgentGateway, controlled_validation
from connectors.discord.models import DiscordInboundMessage


def _gateway(handler) -> DiscordParentAgentGateway:
    return DiscordParentAgentGateway(
        DiscordParentAgentSettings(discord_parent_agent_enabled=True, discord_parent_agent_url="http://iris.private", discord_parent_agent_token="test-token", discord_allowed_user_ids="42", discord_parent_user_id=42),
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


@pytest.mark.asyncio
async def test_private_text_delegation_delivers_only_the_parent_final() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/delegate"
        assert request.headers["x-freyja-delivery-mode"] == "final-only"
        assert request.headers["x-freyja-content-mode"] == "text-only"
        assert json.loads(request.content) == {
            "message": "Return exactly FREYJA_DISCORD_PRIVATE_DELEGATION_OK",
            "conversation_id": "discord:freyja:5e52b6abcf523d6d8ef44f32f772c1bb",
            "delivery_mode": "final-only",
            "content_mode": "text-only",
        }
        return httpx.Response(200, json={"final": "FREYJA_DISCORD_PRIVATE_DELEGATION_OK"})

    gateway = _gateway(handler)
    result = await controlled_validation(gateway)
    assert result.content == "FREYJA_DISCORD_PRIVATE_DELEGATION_OK"
    await gateway._client.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("message", [
    DiscordInboundMessage(message_id="group", channel_id="1", author_id=42, content="hi", is_direct_message=False),
    DiscordInboundMessage(message_id="other", channel_id="1", author_id=7, content="hi", is_direct_message=True),
    DiscordInboundMessage(message_id="media", channel_id="1", author_id=42, content="hi", is_direct_message=True, has_attachments=True),
])
async def test_private_boundary_rejects_non_private_non_parent_or_non_text(message) -> None:
    gateway = _gateway(lambda _: httpx.Response(500))
    assert await gateway.handle(message) is None
    await gateway._client.aclose()


@pytest.mark.asyncio
async def test_non_final_parent_response_is_not_delivered() -> None:
    gateway = _gateway(lambda _: httpx.Response(200, json={"final": "ok", "trace": "not safe"}))
    message = DiscordInboundMessage(message_id="one", channel_id="1", author_id=42, content="hi", is_direct_message=True)
    result = await gateway.handle(message)
    assert result and not result.success
    assert "trace" not in result.content
    await gateway._client.aclose()
