from __future__ import annotations

import httpx
import pytest

from connectors.discord.config import DiscordParentAgentSettings
from connectors.discord.models import DiscordInboundMessage
from connectors.discord.multi_agent_gateway import DiscordMultiAgentGateway


def _gateway(handler) -> DiscordMultiAgentGateway:
    return DiscordMultiAgentGateway(
        DiscordParentAgentSettings(discord_enabled=True, discord_connector_token="test-token", discord_allowed_senders="family=1,joe=2,beth=3,liam=4,system=5", discord_director_url="http://director.invalid"),
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(("author_id", "expected_agent"), [(1, "freyja"), (2, "cloyd-gibbler"), (3, "benedict"), (4, "agent-44"), (5, "smith")])
async def test_each_registered_agent_has_one_private_discord_path(author_id: int, expected_agent: str) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/route"
        assert request.headers["x-freyja-agent-id"] == expected_agent
        assert request.headers["x-freyja-delivery-mode"] == "final-only"
        return httpx.Response(200, json={"response": f"{expected_agent} final"})
    gateway = _gateway(handler)
    result = await gateway.handle(DiscordInboundMessage(message_id=str(author_id), channel_id="dm", author_id=author_id, content="hello", is_direct_message=True))
    assert result and result.success and result.content == f"{expected_agent} final"
    await gateway._client.aclose()


@pytest.mark.asyncio
async def test_discord_withholds_group_media_unknown_and_duplicate_messages() -> None:
    gateway = _gateway(lambda _: httpx.Response(200, json={"response": "never"}))
    cases = [
        DiscordInboundMessage(message_id="group", channel_id="dm", author_id=1, content="hello", is_direct_message=False),
        DiscordInboundMessage(message_id="media", channel_id="dm", author_id=1, content="hello", is_direct_message=True, has_attachments=True),
        DiscordInboundMessage(message_id="unknown", channel_id="dm", author_id=99, content="hello", is_direct_message=True),
    ]
    for message in cases:
        assert await gateway.handle(message) is None
    accepted = DiscordInboundMessage(message_id="once", channel_id="dm", author_id=1, content="hello", is_direct_message=True)
    assert (await gateway.handle(accepted)).success
    assert await gateway.handle(accepted) is None
    await gateway._client.aclose()
