#!/usr/bin/env python3
"""Validate one agent-scoped LobeHub MCP proxy route."""

from __future__ import annotations

import argparse
import asyncio
import json

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def validate(url: str) -> None:
    async with streamable_http_client(url) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            profile = await session.call_tool("tools.profile", {})
            print(json.dumps({
                "tools": [tool.name for tool in tools.tools],
                "profile": json.loads(profile.content[0].text),
            }, sort_keys=True))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    args = parser.parse_args()
    asyncio.run(validate(args.url))


if __name__ == "__main__":
    main()
