from __future__ import annotations

from contextvars import ContextVar
from dataclasses import asdict, dataclass
from fnmatch import fnmatch
from typing import Any, Awaitable, Callable


@dataclass(frozen=True)
class GatewayTool:
    name: str
    category: str
    description: str
    risk: str = "read"


TOOL_CATALOG = (
    GatewayTool("app.preview", "system", "Preview the official Tether installer on Iris; returns a plan requiring local approval."),
    GatewayTool("app.install", "system", "Install and launch Tether from a locally approved plan ID.", "write"),
    GatewayTool("status.check", "system", "Check Freyja Core and downstream service health."),
    GatewayTool("calendar.resolve_date", "calendar", "Resolve natural-language dates deterministically."),
    GatewayTool("calendar.list_events", "calendar", "List calendar events in an authorized time window."),
    GatewayTool("calendar.create_event", "calendar", "Create an Apple Calendar event.", "write"),
    GatewayTool("calendar.delete_event", "calendar", "Delete an approved Freyja smoke event.", "destructive"),
    GatewayTool("home_assistant.read_state", "home", "Read one Home Assistant entity state."),
    GatewayTool("home_assistant.list_states", "home", "List read-only Home Assistant states."),
    GatewayTool("opencode.start", "coding", "Start the managed OpenCode session.", "write"),
    GatewayTool("opencode.run", "coding", "Run a new coding task in an isolated OpenCode session.", "write"),
    GatewayTool("opencode.stop", "coding", "Stop the managed OpenCode session.", "write"),
    GatewayTool("opencode.status", "coding", "Read managed OpenCode session status."),
    GatewayTool("opencode.send", "coding", "Send work to the managed OpenCode session.", "write"),
    GatewayTool("opencode.read", "coding", "Read recent managed OpenCode output."),
    GatewayTool("smith.submit", "coding", "Hand a coding goal to the single Hermes Smith supervisor.", "write"),
    GatewayTool("smith.status", "coding", "Read a Hermes Smith handoff result."),
    GatewayTool("pi.start", "coding", "Start one asynchronous Pi coding worker on Qwen4.", "write"),
    GatewayTool("pi.status", "coding", "Read Pi worker state and recent log output."),
    GatewayTool("pi.feedback", "coding", "Continue a finished Pi worker session with Smith's review and next direction.", "write"),
    GatewayTool("pi.stop", "coding", "Stop a running Pi coding worker.", "write"),
    GatewayTool("cloyd_smith.submit", "coding", "Create a monitored coding job for the Cloyd-Smith worker.", "write"),
    GatewayTool("cloyd_smith.status", "coding", "Read Agent Runs queue and worker progress."),
    GatewayTool("cloyd_smith.follow_up", "coding", "Give the active coding job corrective direction.", "write"),
    GatewayTool("cloyd_smith.stop", "coding", "Stop a queued or running coding job.", "write"),
    GatewayTool("cloyd_smith.replace", "coding", "Replace a blocked job with a narrower coding task.", "write"),
    GatewayTool("memory.search", "memory", "Search the caller's authorized local memory."),
    GatewayTool("memory.write", "memory", "Write an authorized local memory record.", "write"),
    GatewayTool("memory.delete", "memory", "Delete a caller-owned local memory record.", "destructive"),
)

FAMILY_TOOL_POLICY = ("status.*", "calendar.*", "home_assistant.*", "opencode.*", "memory.*")
SMITH_TOOL_POLICY = ("status.check", "memory.search", "pi.*")

AGENT_POLICIES: dict[str, tuple[str, ...]] = {
    "freyja": FAMILY_TOOL_POLICY + ("app.preview", "app.install"),
    "freyja-test": (
        "status.*",
        "calendar.resolve_date",
        "calendar.list_events",
        "calendar.create_event",
        "home_assistant.read_state",
        "home_assistant.list_states",
        "opencode.*",
        "memory.*",
    ),
    # Freyja 6.1 begins with a deliberately read-only parent surface. Later
    # activation stages expand this only after their Core and Discord evidence.
    "freyja61-parent": (
        "status.*",
        "calendar.resolve_date",
        "calendar.list_events",
        "memory.search",
    ),
    "freyja61-research": ("status.*", "memory.search"),
    "freyja61-household": (
        "status.*",
        "calendar.resolve_date",
        "calendar.list_events",
        "home_assistant.read_state",
        "home_assistant.list_states",
        "memory.search",
        "memory.write",
        "memory.delete",
    ),
    "freyja61-coding": ("status.*", "opencode.status", "opencode.read", "memory.search"),
    "cloyd-gibbler": FAMILY_TOOL_POLICY + ("smith.submit", "smith.status"),
    "smith": SMITH_TOOL_POLICY,
    "benedict": FAMILY_TOOL_POLICY,
    "agent-47": FAMILY_TOOL_POLICY,
    "jennacide": FAMILY_TOOL_POLICY,
    "benedict-paralegal": ("status.*",),
    "generic": ("status.*", "memory.search"),
}

_CURRENT_AGENT: ContextVar[str] = ContextVar("freyja_mcp_agent", default="generic")


def set_current_agent(agent_id: str):
    return _CURRENT_AGENT.set(agent_id if agent_id in AGENT_POLICIES else "generic")


def reset_current_agent(token: Any) -> None:
    _CURRENT_AGENT.reset(token)


def current_agent() -> str:
    return _CURRENT_AGENT.get()


def is_allowed(agent_id: str, tool_name: str) -> bool:
    return any(fnmatch(tool_name, pattern) for pattern in AGENT_POLICIES.get(agent_id, AGENT_POLICIES["generic"]))


def discover_tools(query: str = "", category: str = "", limit: int = 20) -> dict[str, Any]:
    agent_id = current_agent()
    words = [word.lower() for word in query.split() if word.strip()]
    matches = []
    for tool in TOOL_CATALOG:
        if not is_allowed(agent_id, tool.name):
            continue
        if category and tool.category != category:
            continue
        haystack = f"{tool.name} {tool.category} {tool.description}".lower()
        if words and not all(word in haystack for word in words):
            continue
        matches.append(asdict(tool))
    bounded_limit = min(max(int(limit), 1), 50)
    return {
        "ok": True,
        "agent_id": agent_id,
        "query": query,
        "category": category,
        "tools": matches[:bounded_limit],
        "count": min(len(matches), bounded_limit),
    }


def profile() -> dict[str, Any]:
    agent_id = current_agent()
    visible = [tool.name for tool in TOOL_CATALOG if is_allowed(agent_id, tool.name)]
    return {"ok": True, "agent_id": agent_id, "tools": visible, "tool_count": len(visible)}


async def dispatch_tool(
    tool_name: str,
    arguments: dict[str, Any],
    caller: Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]],
) -> dict[str, Any]:
    agent_id = current_agent()
    known = any(tool.name == tool_name for tool in TOOL_CATALOG)
    if not known:
        return {"ok": False, "error": f"Unknown gateway tool: {tool_name}"}
    if not is_allowed(agent_id, tool_name):
        return {
            "ok": False,
            "error": "Tool is not allowed for this agent.",
            "agent_id": agent_id,
            "tool": tool_name,
        }
    result = await caller(tool_name, arguments)
    return {**result, "gateway": {"agent_id": agent_id, "tool": tool_name}}
