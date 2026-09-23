#!/usr/bin/env python3
"""Run the deterministic, credential-free Discord parent-agent acceptance check."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PROJECT_ROOT / "src"), str(PROJECT_ROOT)]

import httpx  # noqa: E402
from connectors.discord.config import DiscordParentAgentSettings  # noqa: E402
from connectors.discord.gateway import DiscordParentAgentGateway, controlled_validation  # noqa: E402


async def main() -> int:
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/delegate":
            return httpx.Response(404)
        if request.headers.get("x-freyja-delivery-mode") != "final-only":
            return httpx.Response(400)
        if request.headers.get("x-freyja-content-mode") != "text-only":
            return httpx.Response(400)
        return httpx.Response(200, json={"final": "FREYJA_DISCORD_PRIVATE_DELEGATION_OK"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = DiscordParentAgentSettings(
        discord_parent_agent_enabled=True,
        discord_parent_agent_url="http://iris-controlled-validation.invalid",
        discord_parent_agent_token="redacted-controlled-token",
        discord_allowed_user_ids="424242",
        discord_parent_user_id=424242,
    )
    try:
        result = await controlled_validation(DiscordParentAgentGateway(settings, client=client))
    finally:
        await client.aclose()
    print(json.dumps({"acceptance": "passed", "delivery_mode": "final-only", "content_mode": "text-only", "response": result.content}))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
