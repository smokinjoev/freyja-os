#!/usr/bin/env python3
"""Credential-free deterministic acceptance check for the Freyja 6.2 DM paths."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

import httpx  # noqa: E402
from connectors.discord.config import DiscordParentAgentSettings  # noqa: E402
from connectors.discord.models import DiscordInboundMessage  # noqa: E402
from connectors.discord.multi_agent_gateway import DiscordMultiAgentGateway  # noqa: E402


async def main() -> int:
    observed: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        agent = request.headers.get("x-freyja-agent-id", "")
        if request.url.path != "/route" or agent not in {"freyja", "cloyd-gibbler", "benedict", "agent-44", "smith"}:
            return httpx.Response(400)
        if request.headers.get("x-freyja-delivery-mode") != "final-only" or request.headers.get("x-freyja-content-mode") != "text-only":
            return httpx.Response(400)
        observed.append(agent)
        return httpx.Response(200, json={"response": f"FREYJA_6_2_{agent.upper().replace('-', '_')}_OK"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    gateway = DiscordMultiAgentGateway(
        DiscordParentAgentSettings(
            discord_enabled=True,
            discord_connector_token="redacted-controlled-token",
            discord_director_url="http://controlled-director.invalid",
            discord_allowed_senders="family=1,joe=2,beth=3,liam=4,system=5",
        ),
        client=client,
    )
    try:
        for user_id in range(1, 6):
            response = await gateway.handle(DiscordInboundMessage(message_id=str(user_id), channel_id=f"controlled-{user_id}", author_id=user_id, content="deterministic validation", is_direct_message=True))
            if response is None or not response.success:
                raise RuntimeError("controlled Discord validation failed")
    finally:
        await client.aclose()
    print(json.dumps({"acceptance": "passed", "agents": observed, "delivery_mode": "final-only", "content_mode": "text-only"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
