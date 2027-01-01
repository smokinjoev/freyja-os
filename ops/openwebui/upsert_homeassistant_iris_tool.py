from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from pathlib import Path

from open_webui.models.tools import ToolForm, ToolMeta, Tools
from open_webui.utils.plugin import load_tool_module_by_id
from open_webui.utils.tools import get_tool_specs

TOOL_ID = "home_assistant_iris"
MODEL_IDS = ("qwen3.8-tools:27b", "local-hermes3-musicgen")
DB_PATH = Path("/app/backend/data/webui.db")
BACKUP_DIR = Path("/app/backend/data/backups")
CONTENT = r'''"""Read current Home Assistant state through Iris Core. Read-only; no device controls."""

import httpx

_CORE_URL = "http://100.115.228.56:8510"
_TIMEOUT = 15.0


async def _call_iris(tool: str, arguments: dict) -> dict:
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        response = await client.post(
            f"{_CORE_URL}/tools/call",
            json={"tool": tool, "arguments": arguments},
        )
        response.raise_for_status()
        body = response.json()
    if isinstance(body, dict) and isinstance(body.get("result"), dict):
        body = body["result"]
    if not isinstance(body, dict):
        raise RuntimeError("Iris returned an unexpected response")
    return body


class Tools:
    async def get_home_entity_state(self, entity_id: str) -> str:
        """Read one Home Assistant entity through Iris.

        Args:
          entity_id: Exact entity ID such as light.kitchen or sensor.temperature.
        """
        entity_id = (entity_id or "").strip().lower()
        if "." not in entity_id or len(entity_id) > 160:
            return "Give me a valid Home Assistant entity ID, such as light.kitchen."
        try:
            result = await _call_iris("home_assistant.read_state", {"entity_id": entity_id})
        except httpx.HTTPStatusError as exc:
            return f"Iris could not read Home Assistant (HTTP {exc.response.status_code})."
        except Exception as exc:
            return f"Iris could not read Home Assistant ({type(exc).__name__})."
        if not result.get("live_data_available"):
            return f"Iris has no live Home Assistant data for {entity_id}."
        if result.get("error"):
            return f"Iris reports {entity_id}: {result.get('error')}."
        fields = {k: result.get(k) for k in ("entity_id", "state", "is_on", "area", "location") if result.get(k) is not None}
        return "Current Home Assistant state from Iris: " + str(fields)

    async def list_home_entities(self, domain: str = "") -> str:
        """List current household Home Assistant entities through Iris (read-only).

        Args:
          domain: Optional HA domain filter, for example light, sensor, or climate. Without it, Iris uses its household-safe default domains.
        """
        domain = (domain or "").strip().lower()
        if domain and (not domain.replace("_", "").isalnum() or len(domain) > 50):
            return "Give me a valid Home Assistant domain, such as light or sensor."
        arguments = {"include_all": False}
        if domain:
            arguments["domain"] = domain
        try:
            result = await _call_iris("home_assistant.list_states", arguments)
        except httpx.HTTPStatusError as exc:
            return f"Iris could not list Home Assistant entities (HTTP {exc.response.status_code})."
        except Exception as exc:
            return f"Iris could not list Home Assistant entities ({type(exc).__name__})."
        if not result.get("live_data_available"):
            return "Iris has no live Home Assistant data right now."
        entities = result.get("entities") or []
        visible = []
        for item in entities[:40]:
            if not isinstance(item, dict):
                continue
            visible.append({k: item.get(k) for k in ("entity_id", "friendly_name", "state", "unit_of_measurement") if item.get(k) is not None})
        return f"Iris returned {result.get('count', len(entities))} live entities; showing {len(visible)}. " + str(visible)
'''


def backup_db() -> Path:
    destination_dir = BACKUP_DIR / f"home-assistant-iris-tool-{time.strftime('%Y%m%d-%H%M%S')}"
    destination_dir.mkdir(parents=True, exist_ok=False)
    destination = destination_dir / "webui.db.bak"
    source = sqlite3.connect(DB_PATH)
    target = sqlite3.connect(destination)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    return destination


async def upsert_tool(owner_id: str) -> list[str]:
    tool_instance, frontmatter, _module = await load_tool_module_by_id(TOOL_ID, content=CONTENT)
    specs = get_tool_specs(tool_instance)
    form = ToolForm(
        id=TOOL_ID,
        name="Iris Home Assistant (Read Only)",
        content=CONTENT,
        meta=ToolMeta(
            description="Read Home Assistant entity state and household-safe entity lists through Iris Core. This tool cannot control devices.",
            manifest=frontmatter,
            has_user_valves=False,
        ),
        access_grants=[],
    )
    existing = await Tools.get_tool_by_id(TOOL_ID)
    if existing:
        updated = await Tools.update_tool_by_id(
            TOOL_ID,
            {
                "user_id": owner_id,
                "name": form.name,
                "content": form.content,
                "specs": specs,
                "meta": form.meta.model_dump(),
                "valves": {},
            },
        )
        if updated is None:
            raise RuntimeError("failed to update Iris Home Assistant tool")
    else:
        await Tools.insert_new_tool(owner_id, form, specs)
    return [spec["name"] for spec in specs]


async def main() -> None:
    backup = backup_db()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            f"select id, user_id, base_model_id from model where id in ({','.join('?' for _ in MODEL_IDS)})",
            MODEL_IDS,
        ).fetchall()
        if len(rows) != len(MODEL_IDS):
            raise RuntimeError("one or more expected tool models are unavailable")
        owners = {str(row["user_id"]) for row in rows}
        if len(owners) != 1:
            raise RuntimeError("target models do not share one workspace owner")
        owner_id = next(iter(owners))
        local = next(row for row in rows if row["id"] == "local-hermes3-musicgen")
        if local["base_model_id"] != "hermes3:latest":
            raise RuntimeError("Atlas Local Hermes model base changed; refusing to bind")
    finally:
        conn.close()

    specs = await upsert_tool(owner_id)
    now = int(time.time())
    note = (
        "For current household state questions, use get_home_entity_state or list_home_entities. "
        "These call Iris Core and are read-only; never claim that a device was controlled or changed. "
        "Do not use another route or direct Home Assistant credentials for control."
    )
    conn = sqlite3.connect(DB_PATH)
    try:
        for model_id in MODEL_IDS:
            row = conn.execute("select user_id, meta, params from model where id = ?", (model_id,)).fetchone()
            if row is None or str(row[0]) != owner_id:
                raise RuntimeError(f"model owner changed during setup: {model_id}")
            meta = json.loads(row[1] or "{}")
            params = json.loads(row[2] or "{}")
            tool_ids = list(meta.get("toolIds") or meta.get("tool_ids") or [])
            if TOOL_ID not in tool_ids:
                tool_ids.append(TOOL_ID)
            meta["toolIds"] = tool_ids
            capabilities = meta.setdefault("capabilities", {})
            capabilities["function_calling"] = True
            capabilities["tools"] = True
            system = str(params.get("system") or "")
            if note not in system:
                params["system"] = f"{system.strip()}\n\n{note}".strip()
            conn.execute(
                "update model set meta = ?, params = ?, updated_at = ? where id = ?",
                (json.dumps(meta), json.dumps(params), now, model_id),
            )
        conn.commit()
    finally:
        conn.close()
    print(json.dumps({"backup": str(backup), "tool_id": TOOL_ID, "specs": specs, "models": list(MODEL_IDS)}))


if __name__ == "__main__":
    asyncio.run(main())
