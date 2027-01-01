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
    coding_status_url: str = "http://100.115.228.56:8000/agent-runs/api/status"
    shadow_catalog_urls: tuple[str, ...] = ()
    iris_director_url: str = "http://100.115.228.56:8000"
    federated_tool_prefixes: tuple[str, ...] = ()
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
        "name": "coding_job_submit",
        "description": "Submit a new durable Cloyd-Smith coding job to the Iris OpenCode queue.",
        "input_schema": {
            "type": "object",
            "required": ["objective"],
            "properties": {
                "objective": {"type": "string"},
                "prompt": {"type": "string"},
                "smith_alias": {"type": "string"},
                "scope": {"type": "string"},
                "acceptance_criteria": {"type": "array", "items": {"type": "string"}},
                "check_commands": {"type": "array", "items": {"type": "string"}},
            },
        },
        "risk_level": "write",
        "confirmation_policy": "explicit",
        "tags": ["coding", "code", "job", "create", "submit", "queue", "cloyd", "smith", "opencode"],
        "source": "iris-agent-runs",
    },
    {
        "name": "coding_job_stop",
        "description": "Stop one active durable Cloyd-Smith coding job on Iris by exact job ID.",
        "input_schema": {
            "type": "object",
            "required": ["job_id"],
            "properties": {"job_id": {"type": "string"}},
        },
        "risk_level": "write",
        "confirmation_policy": "explicit",
        "tags": ["coding", "code", "job", "stop", "cancel", "kill", "cloyd", "smith", "opencode"],
        "source": "iris-agent-runs",
    },
    {
        "name": "freyja_home_memory_search",
        "description": "Search the authenticated person's private Freyja memory or shared household/project memory. Private memory is isolated per person.",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "scope": {
                    "type": "string",
                    "enum": ["personal", "household", "project:freyja-os"],
                    "default": "personal",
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
        self._shadow_snapshot: dict[str, Any] = {"enabled": False, "catalogs": {}, "union_count": 0}
        self._federated_tools: list[dict[str, Any]] = []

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
        await self._refresh_shadow_catalogs()
        existing = {str(tool.get("name") or "") for tool in self._catalog}
        self._catalog.extend(tool for tool in self._federated_tools if str(tool.get("name") or "") not in existing)
        return self._catalog

    async def _refresh_shadow_catalogs(self) -> None:
        urls = tuple(url for url in self.config.shadow_catalog_urls if url)
        if not urls:
            self._shadow_snapshot = {"enabled": False, "catalogs": {}, "union_count": 0}
            return
        active_names = {str(tool.get("name") or "") for tool in self._catalog}
        catalogs: dict[str, Any] = {}
        union_names = set(active_names)
        federated: list[dict[str, Any]] = []
        async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
            for url in urls:
                host = httpx.URL(url).host or url
                try:
                    response = await client.get(url)
                    response.raise_for_status()
                    tools = [item for item in response.json().get("tools", []) if item.get("enabled", True)]
                    names = {str(item.get("name") or "") for item in tools}
                    union_names.update(names)
                    for item in tools:
                        name = str(item.get("name") or "")
                        if any(name.startswith(prefix) for prefix in self.config.federated_tool_prefixes):
                            federated.append({**item, "source": "iris-director"})
                    catalogs[host] = {
                        "ok": True,
                        "tool_count": len(names),
                        "new_to_active": sorted(names - active_names),
                        "overlap_count": len(names & active_names),
                    }
                except Exception as exc:  # noqa: BLE001
                    catalogs[host] = {"ok": False, "error": type(exc).__name__}
        self._shadow_snapshot = {
            "enabled": True,
            "catalogs": catalogs,
            "active_count": len(active_names),
            "union_count": len(union_names),
            "promoted_count": len(federated),
        }
        self._federated_tools = federated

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
            "federation_shadow": self._shadow_snapshot,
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
        if tool_name in {"coding_job_submit", "coding_job_stop"}:
            identity = self.identity()
            if identity.person_id != "joe" or identity.actor != "cloyd-gibbler":
                return [_text(_failure(tool_name, "forbidden", "This coding queue belongs to Cloyd's owner.", time.monotonic()))]
            return await self._coding_job_action(tool_name, arguments)
        if tool_name == "freyja_home_memory_search":
            return await self._home_memory_search(arguments)
        if definition.get("source") == "iris-director":
            return await self._call_remote_director(
                self.config.iris_director_url, tool_name, arguments, confirmed=confirmed
            )
        return await self._call_director(tool_name, arguments, confirmed=confirmed)

    async def _home_memory_search(self, arguments: dict[str, Any]) -> list[types.ContentBlock]:
        started = time.monotonic()
        identity = self.identity()
        requested_scope = str(arguments.get("scope") or "personal")
        personal_scope = f"personal:{identity.person_id}"
        scope = personal_scope if requested_scope == "personal" else requested_scope
        if scope.startswith("personal:") and scope != personal_scope:
            return [_text(_failure("freyja_home_memory_search", "forbidden", "Another person's private memory is not accessible.", started))]
        if scope not in {personal_scope, "household", "project:freyja-os"}:
            return [_text(_failure("freyja_home_memory_search", "validation_error", "Unsupported memory scope.", started))]
        params = {
            "scope": scope,
            "q": str(arguments.get("query") or ""),
            "limit": max(1, min(int(arguments.get("limit", 8)), 20)),
        }
        headers = {
            "x-freyja-client-type": "open-webui",
            "x-freyja-client-subject": f"person:{identity.person_id}",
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
                response = await client.get(self.config.coding_status_url)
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
        if runtime.get("ok", False):
            summary_parts.append("Coding runtime is healthy and reachable on Iris.")
        else:
            summary_parts.append(f"Coding runtime unavailable: {runtime.get('error') or 'unknown error'}.")
        if supervisor.get("ok", False):
            summary_parts.append("Cloyd-Smith supervisor heartbeat is healthy and fresh on Iris.")
        else:
            summary_parts.append(f"Supervisor unhealthy: {supervisor.get('error') or supervisor.get('status') or 'unknown error'}.")
        return [_text({
            "ok": True,
            "tool": "coding_job_status",
            "duration_ms": _elapsed(started),
            "output": bounded,
            "summary": " ".join(summary_parts),
            "instruction": "STOP calling tools. Report this fresh Iris status accurately now. Do not repeat older status from conversation history.",
        })]

    async def _coding_job_action(self, tool_name: str, arguments: dict[str, Any]) -> list[types.ContentBlock]:
        started = time.monotonic()
        base = self.config.coding_status_url.rsplit("/status", 1)[0]
        if tool_name == "coding_job_submit":
            url = f"{base}/jobs"
            body = arguments
        else:
            job_id = str(arguments.get("job_id") or "").strip()
            if not job_id:
                return [_text(_failure(tool_name, "validation_error", "job_id is required", started))]
            url = f"{base}/jobs/{job_id}/stop"
            body = None
        try:
            async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
                response = await client.post(url, json=body)
                payload = response.json()
        except Exception as exc:  # noqa: BLE001
            return [_text(_failure(tool_name, "backend_unavailable", f"Iris job request failed: {type(exc).__name__}", started))]
        if response.is_error:
            detail = payload.get("detail") if isinstance(payload, dict) else None
            return [_text(_failure(tool_name, "backend_error", str(detail or f"Iris returned HTTP {response.status_code}"), started, status_code=response.status_code))]
        return [_text({
            "ok": True,
            "tool": tool_name,
            "duration_ms": _elapsed(started),
            "output": payload,
            "instruction": "STOP calling tools. Report the Iris job action and its job ID accurately now.",
        })]

    async def _call_director(self, tool_name: str, arguments: dict[str, Any], *, confirmed: bool) -> list[types.ContentBlock]:
        return await self._call_remote_director(
            self.config.director_url, tool_name, arguments, confirmed=confirmed, token=self.config.director_token
        )

    async def _call_remote_director(
        self,
        base_url: str,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        confirmed: bool,
        token: str = "",
    ) -> list[types.ContentBlock]:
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
                    f"{base_url.rstrip('/')}/tools/{tool_name}/execute",
                    headers=self._headers(token),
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
