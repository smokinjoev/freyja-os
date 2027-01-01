"""Small-schema MCP gateway for Freyja's complete bounded tool catalog.

The model sees three stable MCP tools.  Definitions for the underlying tools
are fetched only when ``tools.search`` finds them, which keeps the ordinary
chat prompt small while retaining access to the complete Director catalog.
"""

from __future__ import annotations

import base64
import contextvars
import json
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx
from mcp import types


_TOKEN_RE = re.compile(r"[a-z0-9]+")
_ALIASES = {
    "picture": "image generate media art photo",
    "drawing": "image generate media art",
    "song": "music generate audio apple play",
    "coding": "code opencode repository cloyd smith job",
    "code": "coding opencode repository cloyd smith job",
    "remember": "memory write save durable personal fact preference",
    "forecast": "weather",
    "lights": "home assistant control state",
    "email": "mail gmail reminder",
    "text": "messages send",
}
_TOOL_NAME_ALIASES = {
    "weather.current": "get_weather",
    "weather_current": "get_weather",
    "weather_get": "get_weather",
    "get_current_weather": "get_weather",
    "weather.forecast": "get_weather",
    "weather_read": "get_weather",
    "weather": "get_weather",
    "image.generate": "generate_image",
    "image_generate": "generate_image",
    "image": "generate_image",
    "music.generate": "generate_music",
    "music_generate": "generate_music",
    "apple.music.play": "apple_music_play_query",
    "apple_music_play": "apple_music_play_query",
    "memory.search": "memory_recall_shared",
    "memory_search": "memory_recall_shared",
    "freyja_home_memory": "freyja_home_memory_search",
    "mcp__vulcan__memory": "freyja_home_memory_search",
    "mcp__vulcan__search_memories": "freyja_home_memory_search",
    "opencode.status": "opencode_status",
}


@dataclass(frozen=True)
class GatewayConfig:
    director_url: str = "http://127.0.0.1:8512"
    media_url: str = "http://100.94.80.21:8890"
    home_memory_url: str = "http://100.119.235.114:8500/freyja-home-memory"
    director_token: str = ""
    media_token: str = ""
    home_memory_token: str = ""
    actor: str = "cloyd-gibbler"
    cache_seconds: float = 30.0
    timeout_seconds: float = 45.0
    generation_timeout_seconds: float = 920.0


@dataclass(frozen=True)
class GatewayIdentity:
    actor: str
    person_id: str = "joe"
    memory_subject: str = "family-member:joe"


_request_identity: contextvars.ContextVar[GatewayIdentity | None] = contextvars.ContextVar(
    "freyja_vulcan_mcp_identity", default=None
)


def set_request_identity(identity: GatewayIdentity) -> contextvars.Token[GatewayIdentity | None]:
    """Bind the authenticated MCP identity to the current async request."""
    return _request_identity.set(identity)


def reset_request_identity(token: contextvars.Token[GatewayIdentity | None]) -> None:
    _request_identity.reset(token)


_VIRTUAL_TOOLS = (
    {
        "name": "generate_image",
        "description": "Generate a new local image from a text prompt on Vulcan.",
        "input_schema": {
            "type": "object",
            "required": ["prompt"],
            "properties": {
                "prompt": {"type": "string", "description": "The image to create."},
                "seed": {"type": "integer", "default": 42},
            },
        },
        "risk_level": "read_only",
        "confirmation_policy": "none",
        "tags": ["image", "picture", "generate", "media", "vulcan"],
        "source": "vulcan-media",
    },
    {
        "name": "generate_music",
        "description": "Generate a new local music clip from a text prompt on Vulcan; this does not play Apple Music.",
        "input_schema": {
            "type": "object",
            "required": ["prompt"],
            "properties": {
                "prompt": {"type": "string", "description": "Style and content of the new music."},
                "seconds": {"type": "integer", "minimum": 3, "maximum": 15, "default": 8},
                "seed": {"type": "integer", "default": 42},
            },
        },
        "risk_level": "read_only",
        "confirmation_policy": "none",
        "tags": ["music", "audio", "generate", "media", "vulcan"],
        "source": "vulcan-media",
    },
    {
        "name": "coding_job_status",
        "description": "Return a bounded summary of current Cloyd-Smith coding jobs, queue health, and backend failures. Use this for coding job status unless a specific job ID is supplied.",
        "input_schema": {"type": "object", "properties": {}},
        "risk_level": "read_only",
        "confirmation_policy": "none",
        "tags": ["coding", "code", "job", "status", "cloyd", "smith", "queue"],
        "source": "vulcan-gateway",
    },
    {
        "name": "freyja_home_memory_search",
        "description": "Search Cloyd's existing scoped Freyja Home Memory, including Joe's memory and the Freyja/Cloyd architecture archive.",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "scope": {
                    "type": "string",
                    "enum": ["personal:joe", "household", "project:freyja-os"],
                    "default": "project:freyja-os",
                },
                "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 8},
            },
        },
        "risk_level": "read_only",
        "required_permission": "personal:memory.read",
        "confirmation_policy": "none",
        "tags": ["memory", "search", "freyja", "cloyd", "architecture", "archive", "raspberry-pi"],
        "source": "atlas-home-memory",
    },
)


class VulcanToolGateway:
    def __init__(self, config: GatewayConfig | None = None) -> None:
        self.config = config or GatewayConfig()
        self._catalog: list[dict[str, Any]] = []
        self._catalog_at = 0.0

    def identity(self) -> GatewayIdentity:
        return _request_identity.get() or GatewayIdentity(actor=self.config.actor)

    def _headers(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"} if token else {}

    async def catalog(self, *, refresh: bool = False) -> list[dict[str, Any]]:
        now = time.monotonic()
        if self._catalog and not refresh and now - self._catalog_at < self.config.cache_seconds:
            return self._catalog
        try:
            async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
                response = await client.get(
                    f"{self.config.director_url.rstrip('/')}/tools",
                    headers=self._headers(self.config.director_token),
                )
                response.raise_for_status()
                remote = response.json().get("tools", [])
        except Exception as exc:  # noqa: BLE001
            if self._catalog:
                return self._catalog
            raise RuntimeError(f"Director tool discovery failed: {type(exc).__name__}") from exc
        normalized = [{**item, "source": "director"} for item in remote if item.get("enabled", True)]
        self._catalog = [*_VIRTUAL_TOOLS, *normalized]
        self._catalog_at = now
        return self._catalog

    async def profile(self) -> dict[str, Any]:
        tools = await self.catalog()
        by_source: dict[str, int] = {}
        confirmations: list[str] = []
        for tool in tools:
            source = str(tool.get("source", "unknown"))
            by_source[source] = by_source.get(source, 0) + 1
            if tool.get("confirmation_policy") not in {None, "", "none"}:
                confirmations.append(str(tool["name"]))
        return {
            "ok": True,
            "agent": self.identity().actor,
            "tool_count": len(tools),
            "by_source": by_source,
            "confirmation_required": confirmations,
            "discovery": "Call tools.search for each capability request; do not claim a tool is unavailable before searching.",
        }

    async def search(self, query: str, category: str = "", limit: int = 3) -> dict[str, Any]:
        lowered_query = query.strip().lower()
        terms = _terms(f"{query} {category}")
        expanded = set(terms)
        for term in terms:
            expanded.update(_terms(_ALIASES.get(term, "")))
        scored: list[tuple[int, str, dict[str, Any]]] = []
        for tool in await self.catalog():
            name = str(tool.get("name", ""))
            tags = " ".join(str(value) for value in tool.get("tags", []))
            description = str(tool.get("description", ""))
            name_terms = _terms(name.replace("_", " ").replace(".", " "))
            tag_terms = _terms(tags)
            description_terms = _terms(description)
            score = sum(8 for term in expanded if term in name_terms)
            score += sum(4 for term in expanded if term in tag_terms)
            score += sum(1 for term in expanded if term in description_terms)
            if name.lower() == query.strip().lower():
                score += 100
            score += _intent_boost(lowered_query, name)
            if score or not expanded:
                scored.append((score, name, tool))
        scored.sort(key=lambda row: (-row[0], row[1]))
        selected = [self._public_definition(tool) for _, _, tool in scored[: max(1, min(limit, 10))]]
        result = {
            "ok": True,
            "query": query,
            "matches": selected,
            "match_count": len(selected),
            "catalog_count": len(await self.catalog()),
        }
        if selected:
            result["recommended_call"] = {
                "tool": selected[0]["name"],
                "instruction": f"Call tools.call with tool exactly '{selected[0]['name']}' and arguments_json matching its input_schema.",
            }
        return result

    @staticmethod
    def _public_definition(tool: dict[str, Any]) -> dict[str, Any]:
        return {
            key: tool.get(key)
            for key in (
                "name",
                "description",
                "input_schema",
                "risk_level",
                "required_permission",
                "confirmation_policy",
                "tags",
                "source",
            )
            if tool.get(key) is not None
        }

    async def call(self, tool_name: str, arguments: dict[str, Any], *, confirmed: bool = False) -> list[types.ContentBlock]:
        catalog = {str(tool["name"]): tool for tool in await self.catalog()}
        requested_name = tool_name
        for prefix in ("freyja-vulcan_", "freyja_vulcan_"):
            if tool_name.startswith(prefix):
                tool_name = tool_name.removeprefix(prefix)
        if tool_name in {"cloyd_smith.status", "cloyd_smith_status"} and not arguments.get("job_id"):
            tool_name = "coding_job_status"
        else:
            tool_name = _TOOL_NAME_ALIASES.get(tool_name, tool_name)
        if tool_name not in catalog:
            normalized = re.sub(r"[^a-z0-9]+", "_", tool_name.lower()).strip("_")
            exact_normalized = [name for name in catalog if name.lower() == normalized]
            if len(exact_normalized) == 1:
                tool_name = exact_normalized[0]
        definition = catalog.get(tool_name)
        if definition is None:
            return [_text({"ok": False, "error_code": "tool_not_found", "error": f"Tool '{requested_name}' was not found. Search the catalog again."})]
        confirmation = definition.get("confirmation_policy")
        if confirmation not in {None, "", "none"} and not confirmed:
            return [_text({
                "ok": False,
                "error_code": "approval_required",
                "approval_required": True,
                "tool": tool_name,
                "message": "Ask the user for explicit confirmation, then call again with confirmed=true.",
                "confirmation_policy": confirmation,
            })]
        if tool_name == "get_weather" and "request_type" not in arguments:
            arguments = {**arguments, "request_type": "current"}
        if tool_name == "get_weather" and "location" not in arguments and arguments.get("city"):
            arguments = {**arguments, "location": arguments.pop("city")}
        if definition.get("source") == "vulcan-media":
            return await self._call_media(tool_name, arguments)
        if tool_name == "coding_job_status":
            return await self._coding_job_status()
        if tool_name == "freyja_home_memory_search":
            return await self._home_memory_search(arguments)
        return await self._call_director(tool_name, arguments, confirmed=confirmed)

    async def _home_memory_search(self, arguments: dict[str, Any]) -> list[types.ContentBlock]:
        started = time.monotonic()
        identity = self.identity()
        scope = str(arguments.get("scope") or "project:freyja-os")
        if scope not in {"personal:joe", "household", "project:freyja-os"}:
            return [_text(_failure("freyja_home_memory_search", "validation_error", "Unsupported memory scope.", started))]
        params = {
            "scope": scope,
            "q": str(arguments.get("query") or ""),
            "limit": max(1, min(int(arguments.get("limit", 8)), 20)),
        }
        headers = {
            "x-freyja-client-type": "open-webui",
            "x-freyja-client-subject": f"agent:{identity.actor}",
            "x-freyja-account-owner": identity.person_id,
        }
        if self.config.home_memory_token:
            headers["x-api-key"] = self.config.home_memory_token
        try:
            async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
                response = await client.get(
                    f"{self.config.home_memory_url.rstrip('/')}/search", params=params, headers=headers
                )
                response.raise_for_status()
                body = response.json()
        except Exception as exc:  # noqa: BLE001
            return [_text(_failure("freyja_home_memory_search", "backend_unavailable", f"Home Memory request failed: {type(exc).__name__}", started))]
        records = body.get("records", []) if isinstance(body, dict) else []
        return [_text({
            "ok": True,
            "tool": "freyja_home_memory_search",
            "duration_ms": _elapsed(started),
            "scope": scope,
            "records": records,
            "count": len(records),
            "instruction": "STOP calling tools. Report these scoped memory results accurately; an empty list means no matching memory.",
        })]

    async def _coding_job_status(self) -> list[types.ContentBlock]:
        started = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
                response = await client.get(f"{self.config.director_url.rstrip('/')}/agent-runs/api/status")
                response.raise_for_status()
                body = response.json()
        except Exception as exc:  # noqa: BLE001
            return [_text(_failure("coding_job_status", "backend_unavailable", f"Job status failed: {type(exc).__name__}", started))]
        bounded = {
            "active_count": body.get("active_count"),
            "attention_count": body.get("attention_count"),
            "queue": body.get("queue"),
            "runtime": body.get("runtime"),
            "supervisor": body.get("supervisor"),
            "diagnostics": (body.get("diagnostics") or [])[:5],
            "runs": (body.get("runs") or [])[:5],
        }
        runtime = bounded.get("runtime") or {}
        supervisor = bounded.get("supervisor") or {}
        summary_parts = [f"Active coding jobs: {bounded.get('active_count') or 0}."]
        if not runtime.get("ok", False):
            summary_parts.append(f"Coding runtime unavailable: {runtime.get('error') or 'unknown error'}.")
        if not supervisor.get("ok", False):
            summary_parts.append(f"Supervisor unhealthy: {supervisor.get('error') or supervisor.get('status') or 'unknown error'}.")
        return [_text({
            "ok": True,
            "tool": "coding_job_status",
            "duration_ms": _elapsed(started),
            "output": bounded,
            "summary": " ".join(summary_parts),
            "instruction": "STOP calling tools. Report this bounded status accurately now.",
        })]

    async def _call_director(self, tool_name: str, arguments: dict[str, Any], *, confirmed: bool) -> list[types.ContentBlock]:
        identity = self.identity()
        metadata = {
            "agent_id": identity.actor,
            "person": {"person_id": identity.person_id},
            "memory_principal": {
                "client_type": "agent",
                "client_subject": identity.memory_subject,
                "account_owner": identity.person_id,
            },
            "director_authorized": True,
            "approval_granted": confirmed,
            "mcp_gateway": "vulcan",
        }
        payload = {"arguments": arguments, "actor": identity.actor, "metadata": metadata}
        started = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
                response = await client.post(
                    f"{self.config.director_url.rstrip('/')}/tools/{tool_name}/execute",
                    headers=self._headers(self.config.director_token),
                    json=payload,
                )
                body = response.json()
        except Exception as exc:  # noqa: BLE001
            return [_text(_failure(tool_name, "backend_unavailable", f"Director request failed: {type(exc).__name__}", started))]
        if response.is_error:
            detail = body.get("detail") if isinstance(body, dict) else None
            return [_text(_failure(tool_name, "backend_error", str(detail or f"Director returned HTTP {response.status_code}"), started, status_code=response.status_code))]
        output = body.get("output", {}) if isinstance(body, dict) else {}
        if isinstance(output, dict) and output.get("error"):
            return [_text(_failure(tool_name, "tool_error", str(output["error"]), started, result=body))]
        return [_text({
            "ok": True,
            "tool": tool_name,
            "duration_ms": _elapsed(started),
            "output": output,
            "instruction": "STOP calling tools. Answer the user now from this successful result.",
        })]

    async def _call_media(self, tool_name: str, arguments: dict[str, Any]) -> list[types.ContentBlock]:
        kind = "image" if tool_name == "generate_image" else "music"
        payload = {
            "kind": kind,
            "prompt": str(arguments.get("prompt", "")),
            "seed": int(arguments.get("seed", 42)),
            "seconds": int(arguments.get("seconds", 8)),
        }
        started = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=self.config.generation_timeout_seconds) as client:
                response = await client.post(
                    f"{self.config.media_url.rstrip('/')}/generate",
                    headers=self._headers(self.config.media_token),
                    json=payload,
                )
                content = response.content
        except Exception as exc:  # noqa: BLE001
            return [_text(_failure(tool_name, "backend_unavailable", f"Media request failed: {type(exc).__name__}", started))]
        if response.is_error:
            try:
                detail = response.json().get("detail")
            except Exception:  # noqa: BLE001
                detail = None
            return [_text(_failure(tool_name, "backend_error", str(detail or f"Media service returned HTTP {response.status_code}"), started, status_code=response.status_code))]
        summary = _text({
            "ok": True,
            "tool": tool_name,
            "duration_ms": _elapsed(started),
            "bytes": len(content),
            "instruction": "STOP calling tools. Tell the user the requested media was generated successfully.",
        })
        encoded = base64.b64encode(content).decode("ascii")
        if kind == "image":
            return [summary, types.ImageContent(type="image", data=encoded, mimeType="image/png")]
        return [summary, types.AudioContent(type="audio", data=encoded, mimeType="audio/wav")]


def _terms(value: str) -> set[str]:
    return set(_TOKEN_RE.findall(value.lower()))


def _intent_boost(query: str, name: str) -> int:
    """Favor the canonical tool when several catalog entries share keywords."""
    query_terms = _terms(query)
    rules = (
        ("get_weather", ("weather",), ("event",)),
        ("get_weather", ("forecast",), ("event",)),
        ("event_weather", ("event", "weather"), ()),
        ("generate_image", ("generate", "picture"), ()),
        ("generate_image", ("generate", "image"), ()),
        ("generate_music", ("generate", "music"), ("apple", "play")),
        ("apple_music_play_query", ("apple", "music", "play"), ("generate",)),
        ("apple_music_current_track", ("apple", "music", "current"), ("play", "start")),
        ("apple_music_current_track", ("player", "state"), ("play", "start")),
        ("cloyd_smith_status", ("job", "status"), ()),
        ("coding_job_status", ("job", "status"), ()),
        ("coding_job_status", ("coding", "status"), ()),
        ("coding_job_status", ("cloyd", "smith", "status"), ()),
        ("coding_job_status", ("cloyd", "smith", "job"), ()),
        ("memory_recall_shared", ("memory",), ("conversation",)),
        ("memory_write_shared", ("remember",), ("recall", "search", "find")),
        ("memory_write_shared", ("memory", "write"), ("recall", "search", "find")),
        ("freyja_home_memory_search", ("memory",), ("conversation",)),
        ("freyja_home_memory_search", ("freyja", "architecture"), ()),
        ("recall_conversation", ("conversation",), ()),
    )
    score = 0
    for target, required, excluded in rules:
        if name == target and all(term in query_terms for term in required) and not any(
            term in query_terms for term in excluded
        ):
            score += 40
    return score


def _text(payload: dict[str, Any]) -> types.TextContent:
    return types.TextContent(type="text", text=json.dumps(payload, separators=(",", ":"), sort_keys=True))


def _elapsed(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _failure(tool: str, code: str, message: str, started: float, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "tool": tool, "error_code": code, "error": message, "duration_ms": _elapsed(started), **extra}
