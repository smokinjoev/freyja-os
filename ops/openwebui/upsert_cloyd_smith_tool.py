from __future__ import annotations

import asyncio
import json

from create_iris_tools import CLOYD_SMITH_LOOP, upsert_tool


async def main() -> None:
    await upsert_tool(
        "cloyd_smith_loop",
        "Cloyd Smith Loop 5.2",
        "Durable Agent Runs job receipts, progress, verification, and follow-up for Smith coding work.",
        CLOYD_SMITH_LOOP,
    )
    from open_webui.models.tools import Tools

    tool = await Tools.get_tool_by_id("cloyd_smith_loop")
    print(json.dumps({"id": tool.id, "name": tool.name, "active": tool.is_active, "specs": tool.specs}, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
