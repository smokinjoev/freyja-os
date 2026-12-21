#!/usr/bin/env python3
"""Attach the Vulcan MCP gateway to Cloyd while preserving a rollback export."""

from __future__ import annotations

import datetime
import json
import urllib.parse
import urllib.request
from pathlib import Path


MODEL_ID = "agent/cloyd-gibbler"
BASE_URL = "http://127.0.0.1:3001/api/v1/models"
MARKER = "Freyja Vulcan MCP gateway (authoritative tool-discovery rule):"
BLOCK = """

Freyja Vulcan MCP gateway (authoritative tool-discovery rule):
- The `freyja-vulcan` MCP connector is attached by default and exposes `tools.search`, `tools.call`, and `tools.profile`.
- For current data, personal data, system state, or an action, call `tools.search` with the exact user intent. It searches the complete authorized Freyja catalog, including media, Apple, weather, memory, Home Assistant, messaging, calendar, web, coding, and status tools.
- Invoke a returned capability with `tools.call`; pass its arguments as JSON. Do not claim a tool is unavailable until `tools.search` returns no relevant match.
- If `tools.call` returns `approval_required`, ask for explicit confirmation and retry with `confirmed=true` only after the user confirms.
- When `tools.call` returns `ok=true`, use that result in the answer immediately. Never repeat an identical successful call.
- Do not call tools for ordinary conversation, fiction, or timeless knowledge. Ignore earlier prompt wording that says a capability is absent merely because its direct schema is not attached.
"""


def request(url: str, api_key: str, payload: dict | None = None) -> dict:
    headers = {"Authorization": f"Bearer {api_key}"}
    data = None
    method = "GET"
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode()
        method = "POST"
    with urllib.request.urlopen(
        urllib.request.Request(url, data=data, headers=headers, method=method), timeout=30
    ) as response:
        return json.load(response)


def main() -> None:
    api_key = (Path.home() / ".freyja/open-webui-api-key").read_text().strip()
    url = BASE_URL + "/model?id=" + urllib.parse.quote(MODEL_ID, safe="")
    model = request(url, api_key)
    timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = Path.home() / "freyja-os/backups" / f"cloyd-vulcan-mcp-{timestamp}.json"
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_text(json.dumps(model, indent=2))
    backup.chmod(0o600)

    system = str(model["params"].get("system", ""))
    # Remove the obsolete Open WebUI deferred-tool block. It teaches the model
    # to call a second search/call wrapper and causes double discovery.
    if "\nTool discovery:" in system:
        system = system.split("\nTool discovery:", 1)[0]
    elif MARKER in system:
        system = system.split("\n\n" + MARKER, 1)[0]
    model["params"]["system"] = system.rstrip() + BLOCK
    model["meta"]["toolIds"] = ["server:mcp:freyja-vulcan"]
    model["meta"]["filterIds"] = [
        item for item in (model["meta"].get("filterIds") or []) if item != "cloyd_media_defaults"
    ]
    payload = {
        key: model[key]
        for key in ("id", "base_model_id", "name", "meta", "params", "access_grants", "is_active")
    }
    payload["commit_message"] = "Attach selective Freyja Vulcan MCP gateway by default"
    updated = request(BASE_URL + "/model/update", api_key, payload)
    print(
        json.dumps(
            {
                "updated": updated.get("id"),
                "tool_ids": updated.get("meta", {}).get("toolIds"),
                "backup": str(backup),
                "system_chars": len(updated.get("params", {}).get("system", "") or ""),
            }
        )
    )


if __name__ == "__main__":
    main()
