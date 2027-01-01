from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from freyja.config import settings
from freyja.tools.models import ToolDefinition, ToolExecutionRequest, ToolRiskLevel
from freyja.tools.registry import ToolRegistry


# OpenCode coding workers use the local Vulcan coding model. Smith can review
# and direct work separately; the worker's model does not determine where files
# are edited (the OpenCode server still runs on this Mac).
MODEL = {"providerID": "vulcan-nexus", "modelID": "qwen3-coder-next"}
DEFAULT_FIRST_RESPONSE_TIMEOUT_SECONDS = "900"
ATLAS_DASHBOARD_ALIAS = "atlas-dashboard"
ATLAS_DASHBOARD_DIRECTORY = "/home/joe/cloyd-services"
PROMPT_GUARDRAILS = (
    "OpenCode safety guardrails: stay in the configured working directory; "
    "do not use nonexistent Linux paths such as /home/joe/freyja-config on this Mac; "
    "use bounded shell commands such as tail -n 200 or timeout-wrapped commands for logs; "
    "do not directly read large or blocking log files."
)


def _password(password_file: str | None = None) -> str:
    path = Path(password_file or settings.opencode_password_file).expanduser()
    return path.read_text(encoding="utf-8").strip()


def _request(
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    *,
    query: dict[str, str] | None = None,
    base_url: str | None = None,
    username: str | None = None,
    password_file: str | None = None,
    timeout_seconds: float | None = None,
) -> Any:
    if query:
        path = f"{path}?{urllib.parse.urlencode(query)}"
    data = None if body is None else json.dumps(body).encode("utf-8")
    try:
        request = urllib.request.Request(
            f"{(base_url or settings.opencode_base_url).rstrip('/')}{path}",
            data=data,
            method=method,
        )
        if settings.opencode_auth_enabled:
            credentials = f"{username or settings.opencode_username}:{_password(password_file)}".encode("utf-8")
            request.add_header("authorization", "Basic " + base64.b64encode(credentials).decode("ascii"))
        if body is not None:
            request.add_header("content-type", "application/json")
        timeout = timeout_seconds if timeout_seconds is not None else float(os.environ.get("OPENCODE_REQUEST_TIMEOUT_SECONDS", DEFAULT_FIRST_RESPONSE_TIMEOUT_SECONDS))
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        return {"ok": False, "status": exc.code, "error": detail}
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    if not payload:
        return {"ok": True}
    result = json.loads(payload)
    if isinstance(result, dict):
        result.setdefault("ok", True)
    return result


def _cloyd_core_status(alias: str) -> dict[str, Any] | None:
    """Read status through Iris Core; never falls back silently on auth errors."""
    token_path = Path(settings.cloyd_core_mcp_token_file).expanduser()
    if not token_path.is_file():
        return None
    token = token_path.read_text(encoding="utf-8").strip()
    if not token:
        return None
    url = settings.cloyd_core_mcp_url
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    def post(payload: dict[str, Any], session_id: str | None = None) -> tuple[dict[str, Any], str | None]:
        request = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
        if session_id:
            request.add_header("Mcp-Session-Id", session_id)
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read().decode("utf-8")
            if not raw.strip():
                return {}, response.headers.get("Mcp-Session-Id")
            payload = raw
            if raw.lstrip().startswith("event:"):
                payload = next((line.removeprefix("data: ") for line in raw.splitlines() if line.startswith("data: ")), "{}")
            return json.loads(payload), response.headers.get("Mcp-Session-Id")
    try:
        _, session_id = post({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"freyja-director","version":"1"}}})
        if not session_id:
            return {"ok": False, "error": "Iris Core did not create an MCP session."}
        post({"jsonrpc":"2.0","method":"notifications/initialized"}, session_id)
        result, _ = post({"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"opencode.status","arguments":{"alias":alias}}}, session_id)
        content = ((result.get("result") or {}).get("content") or [{}])[0].get("text", "")
        decoded = json.loads(content) if content else {"ok": False, "error": "Iris Core returned no status."}
        return decoded if isinstance(decoded, dict) else {"ok": False, "error": "Invalid Iris Core status."}
    except (OSError, ValueError, urllib.error.HTTPError) as exc:
        return {"ok": False, "error": f"Iris Core status request failed: {exc}"}


def opencode_health(*, alias: str | None = None, timeout_seconds: float = 5.0) -> dict[str, Any]:
    """Check whether the configured OpenCode runtime answers authenticated status calls."""
    config = _session_config(alias) if alias else {}
    result = _request(
        "GET",
        "/session/status",
        timeout_seconds=timeout_seconds,
        base_url=config.get("base_url"),
        username=config.get("username"),
        password_file=config.get("password_file"),
    )
    if not result.get("ok", True):
        return {
            "ok": False,
            "alias": alias or "",
            "base_url": config.get("base_url") or settings.opencode_base_url,
            "error": str(result.get("error") or result),
        }
    session_count = len([key for key in result if key != "ok"]) if isinstance(result, dict) else 0
    return {
        "ok": True,
        "alias": alias or "",
        "base_url": config.get("base_url") or settings.opencode_base_url,
        "session_count": session_count,
    }


def _load_aliases() -> dict[str, Any]:
    path = Path(settings.opencode_session_registry_path).expanduser()
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _save_aliases(aliases: dict[str, Any]) -> None:
    path = Path(settings.opencode_session_registry_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Readers run in the Director and OpenCode control processes. Replace the
    # registry atomically so a concurrent read can never observe half-written
    # JSON and lose routing information for a live worker session.
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(json.dumps(aliases, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.chmod(0o600)
    temporary.replace(path)


def _session_config(alias_or_session: str) -> dict[str, str]:
    if alias_or_session.startswith("ses_"):
        # Session IDs are durable job identities. Keep a direct registry entry
        # for every session so another job changing the human alias cannot
        # redirect status, output, or follow-up calls to its session.
        aliases = _load_aliases()
        entry = aliases.get(alias_or_session)
        if isinstance(entry, dict):
            config = {
                "session": alias_or_session,
                "base_url": str(entry.get("base_url") or settings.opencode_base_url),
                "username": str(entry.get("username") or settings.opencode_username),
            }
            if entry.get("password_file"):
                config["password_file"] = str(entry["password_file"])
            return config
        for entry in aliases.values():
            if isinstance(entry, dict) and entry.get("session") == alias_or_session:
                config = {
                    "session": alias_or_session,
                    "base_url": str(entry.get("base_url") or settings.opencode_base_url),
                    "username": str(entry.get("username") or settings.opencode_username),
                }
                if entry.get("password_file"):
                    config["password_file"] = str(entry["password_file"])
                return config
        return {"session": alias_or_session}
    aliases = _load_aliases()
    entry = aliases.get(alias_or_session)
    if isinstance(entry, str):
        return {"session": entry}
    if isinstance(entry, dict) and isinstance(entry.get("session"), str):
        config = {
            "session": entry["session"],
            "base_url": str(entry.get("base_url") or settings.opencode_base_url),
            "username": str(entry.get("username") or settings.opencode_username),
        }
        if entry.get("password_file"):
            config["password_file"] = str(entry["password_file"])
        return config
    return {}


def _session_prompt_alias(alias_or_session: str) -> str:
    """Retain host-specific instructions when callers use a durable session ID."""
    if not alias_or_session.startswith("ses_"):
        return alias_or_session
    aliases = _load_aliases()
    entry = aliases.get(alias_or_session)
    if isinstance(entry, dict) and entry.get("prompt_alias"):
        return str(entry["prompt_alias"])
    # Older registries did not persist prompt context. Recover it only from
    # an alias that still points to this exact session, never from host guesses.
    for alias, entry in aliases.items():
        if not alias.startswith("ses_") and (
            entry == alias_or_session
            or isinstance(entry, dict) and entry.get("session") == alias_or_session
        ):
            return str(entry.get("prompt_alias") or alias) if isinstance(entry, dict) else alias
    return alias_or_session


def _recent_action(parts: list[dict[str, Any]]) -> dict[str, Any] | None:
    for part in reversed(parts):
        if part.get("type") != "tool":
            continue
        state = part.get("state") or {}
        return {
            "tool": part.get("tool"),
            "status": state.get("status"),
            "input": state.get("input"),
            "output": state.get("output"),
            "error": state.get("error"),
        }
    return None


def _message_requests_input(messages: Any) -> bool:
    """Recognize OpenCode tool permission prompts without treating any mention as a wait."""
    if not isinstance(messages, list):
        return False
    for message in messages:
        parts = message.get("parts", []) if isinstance(message, dict) else []
        for part in parts:
            if not isinstance(part, dict):
                continue
            state = part.get("state") or {}
            status = str(state.get("status") or "").lower()
            detail = " ".join(str(state.get(key) or "") for key in ("title", "error", "output", "input")).lower()
            # OpenCode's approval gate is represented as a pending tool part.
            if status in {"pending", "running"} and any(word in detail for word in ("permission", "approval", "external_directory", "confirm")):
                return True
            if part.get("type") in {"permission", "approval"}:
                return True
    return False


def _summarize_message(session_id: str, result: dict[str, Any]) -> dict[str, Any]:
    parts = result.get("parts", []) if isinstance(result, dict) else []
    text = "\n".join(part.get("text", "") for part in parts if part.get("type") == "text").strip()
    action = _recent_action(parts)
    output = text or ((action or {}).get("output") or "")
    info = result.get("info") or {}
    return {
        "session": session_id,
        "state": "completed" if info.get("time", {}).get("completed") else "working",
        "agent": info.get("agent"),
        "working_directory": (info.get("path") or {}).get("cwd"),
        "message": info.get("id"),
        "recent_action": action,
        "result": output,
    }


def _valid_directory(directory: str) -> tuple[bool, str]:
    if not directory:
        return True, ""
    path = Path(directory).expanduser()
    if not path.exists():
        return False, f"OpenCode directory does not exist: {directory}"
    if not path.is_dir():
        return False, f"OpenCode directory is not a directory: {directory}"
    return True, str(path)


def _guard_prompt(prompt: str, *, alias: str = "") -> str:
    if alias == ATLAS_DASHBOARD_ALIAS:
        guardrails = (
            "OpenCode safety guardrails: this session runs on Atlas Linux. Stay inside "
            f"{ATLAS_DASHBOARD_DIRECTORY}; do not switch to an Iris /Users checkout. "
            "Use bounded commands and do not restart or recreate services unless requested."
        )
        return f"{guardrails}\n\n{prompt}"
    if PROMPT_GUARDRAILS in prompt:
        return prompt
    workspace = str(Path(settings.repository_root).expanduser())
    workspace_rule = (
        f"Your repository is {workspace}. Use relative paths from that directory; "
        f"never invent or access another /Users/... project path."
    )
    return f"{PROMPT_GUARDRAILS}\n{workspace_rule}\n\n{prompt}"


async def _opencode_start(request: ToolExecutionRequest) -> dict[str, Any]:
    args = request.arguments or {}
    alias = str(args.get("alias") or "coder").strip()
    directory = str(args.get("directory") or "").strip()
    if alias == ATLAS_DASHBOARD_ALIAS and directory == ATLAS_DASHBOARD_DIRECTORY:
        # The Atlas OpenCode server validates this Linux path. Iris cannot
        # stat it locally because the two workers run on different hosts.
        directory_ok, directory_or_error = True, directory
    else:
        directory_ok, directory_or_error = _valid_directory(directory)
    if not directory_ok:
        return {"ok": False, "error": directory_or_error}
    directory = directory_or_error
    query = {"directory": directory} if directory else None
    existing_config = _session_config(alias)
    result = _request(
        "POST",
        "/session",
        {"title": alias},
        query=query,
        base_url=existing_config.get("base_url"),
        username=existing_config.get("username"),
        password_file=existing_config.get("password_file"),
    )
    if not result.get("ok", True):
        return result
    aliases = _load_aliases()
    previous = aliases.get(alias)
    previous_config = previous if isinstance(previous, dict) else {}
    if previous_config.get("session"):
        old_session = str(previous_config["session"])
        aliases[old_session] = {
            "session": old_session,
            "prompt_alias": str(previous_config.get("prompt_alias") or alias),
            "base_url": str(previous_config.get("base_url") or existing_config.get("base_url") or settings.opencode_base_url),
            "username": str(previous_config.get("username") or existing_config.get("username") or settings.opencode_username),
            **({"password_file": str(previous_config["password_file"])} if previous_config.get("password_file") else {}),
        }
    aliases[alias] = {
        "base_url": existing_config.get("base_url") or str(previous_config.get("base_url") or settings.opencode_base_url),
        "session": result["id"],
        "prompt_alias": alias,
        "username": existing_config.get("username") or str(previous_config.get("username") or settings.opencode_username),
    }
    password_file = existing_config.get("password_file") or previous_config.get("password_file")
    if password_file:
        aliases[alias]["password_file"] = str(password_file)
    # Preserve a stable address for this session even after a later job
    # replaces the alias's current session.
    aliases[str(result["id"])] = {
        "session": str(result["id"]),
        "prompt_alias": alias,
        "base_url": aliases[alias]["base_url"],
        "username": aliases[alias]["username"],
        **({"password_file": aliases[alias]["password_file"]} if aliases[alias].get("password_file") else {}),
    }
    _save_aliases(aliases)
    return {
        "ok": True,
        "alias": alias,
        "session": result["id"],
        "working_directory": result.get("directory"),
        "state": "idle",
    }


async def _opencode_send(request: ToolExecutionRequest) -> dict[str, Any]:
    args = request.arguments or {}
    alias = str(args.get("alias") or "coder").strip()
    prompt = str(args.get("prompt") or "").strip()
    timeout_seconds = float(
        args.get("timeout_seconds")
        or os.environ.get("CLOYD_SMITH_FIRST_RESPONSE_BUDGET_SECONDS")
        or os.environ.get("OPENCODE_REQUEST_TIMEOUT_SECONDS", DEFAULT_FIRST_RESPONSE_TIMEOUT_SECONDS)
    )
    session_config = _session_config(alias)
    if not session_config:
        directory = str(args.get("directory") or settings.repository_root).strip()
        directory_ok, directory_or_error = _valid_directory(directory)
        if not directory_ok:
            return {"ok": False, "error": directory_or_error}
        directory = directory_or_error
        start_result = _request("POST", "/session", {"title": alias}, query={"directory": directory})
        if not start_result.get("ok", True):
            return start_result
        aliases = _load_aliases()
        aliases[alias] = {
            "base_url": settings.opencode_base_url,
            "session": start_result["id"],
            "prompt_alias": alias,
            "username": settings.opencode_username,
        }
        aliases[str(start_result["id"])] = {
            "base_url": settings.opencode_base_url,
            "session": start_result["id"],
            "prompt_alias": alias,
            "username": settings.opencode_username,
        }
        _save_aliases(aliases)
        session_config = {"session": start_result["id"]}
    session_id = session_config["session"]
    message_id = str(args.get("submission_id") or args.get("message_id") or f"msg_{uuid.uuid4().hex}")
    result = _request(
        "POST",
        f"/session/{session_id}/prompt_async",
        {
            "messageID": message_id,
            "model": MODEL,
            "agent": "build",
            "tools": {"task": False, "subagent": False},
            "parts": [{"type": "text", "text": _guard_prompt(prompt, alias=_session_prompt_alias(alias))}],
        },
        base_url=session_config.get("base_url"),
        username=session_config.get("username"),
        password_file=session_config.get("password_file"),
        timeout_seconds=timeout_seconds,
    )
    if not result.get("ok", True):
        return result
    session = _request(
        "GET",
        f"/session/{session_id}",
        base_url=session_config.get("base_url"),
        username=session_config.get("username"),
        password_file=session_config.get("password_file"),
        timeout_seconds=10,
    )
    return {
        "ok": True,
        "session": session_id,
        "submission_id": message_id,
        "message": message_id,
        "state": "submitted",
        "agent": "build",
        "working_directory": session.get("directory") if isinstance(session, dict) else None,
    }


async def _opencode_shell(request: ToolExecutionRequest) -> dict[str, Any]:
    args = request.arguments or {}
    alias = str(args.get("alias") or "coder").strip()
    command = str(args.get("command") or "").strip()
    session_config = _session_config(alias)
    if not session_config:
        return {"ok": False, "error": f"Unknown OpenCode session alias: {alias}"}
    session_id = session_config["session"]
    result = _request(
        "POST",
        f"/session/{session_id}/shell",
        {"agent": "build", "model": MODEL, "command": command},
        base_url=session_config.get("base_url"),
        username=session_config.get("username"),
        password_file=session_config.get("password_file"),
    )
    if not result.get("ok", True):
        return result
    return {"ok": True, **_summarize_message(session_id, result)}


async def _opencode_status(request: ToolExecutionRequest) -> dict[str, Any]:
    args = request.arguments or {}
    alias = str(args.get("alias") or "coder").strip()
    if request.actor == "agent:cloyd-gibbler":
        core_result = _cloyd_core_status("freyja-core-coder")
        if core_result is not None:
            return core_result
    session_config = _session_config(alias)
    if not session_config:
        return {"ok": False, "error": f"Unknown OpenCode session alias: {alias}"}
    session_id = session_config["session"]
    request_config = {
        "base_url": session_config.get("base_url"),
        "username": session_config.get("username"),
        "password_file": session_config.get("password_file"),
    }
    session = _request("GET", f"/session/{session_id}", **request_config)
    if not isinstance(session, dict) or not session.get("ok", True):
        return {"ok": False, "session": session_id, "state": "unknown", "error": "Unable to read coding session"}
    directory = session.get("directory")
    if not directory:
        return {"ok": False, "session": session_id, "state": "unknown", "error": "Coding session has no directory; cannot determine status"}
    statuses = _request("GET", "/session/status", query={"directory": directory}, **request_config)
    if not isinstance(statuses, dict) or not statuses.get("ok", True):
        return {"ok": False, "session": session_id, "state": "unknown", "error": "Unable to read project-scoped coding status"}
    messages = _request("GET", f"/session/{session_id}/message", query={"limit": "25"}, **request_config)
    assistant_messages = [
        item for item in messages
        if isinstance(item, dict) and (item.get("info") or {}).get("role") == "assistant"
    ] if isinstance(messages, list) else []
    latest_assistant = max(
        assistant_messages,
        key=lambda item: int(((item.get("info") or {}).get("time") or {}).get("created") or 0),
        default={},
    )
    user_messages = [
        item for item in messages
        if isinstance(item, dict) and (item.get("info") or {}).get("role") == "user"
    ] if isinstance(messages, list) else []
    latest_user = max(
        user_messages,
        key=lambda item: int(((item.get("info") or {}).get("time") or {}).get("created") or 0),
        default={},
    )
    latest_info = latest_assistant.get("info", {})
    user_info = latest_user.get("info", {})
    # Parent IDs identify the request even when timestamps tie or an older
    # response finishes after a newer request has already been submitted.
    if user_info.get("id") and latest_info.get("parentID"):
        current_turn = latest_info["parentID"] == user_info["id"]
    elif latest_user:
        assistant_created = (latest_info.get("time") or {}).get("created")
        user_created = (user_info.get("time") or {}).get("created")
        current_turn = bool(assistant_created and user_created and assistant_created > user_created)
    else:
        current_turn = True
    parts = latest_assistant.get("parts", []) if current_turn else []
    latest_time = latest_info.get("time", {}) if isinstance(latest_info, dict) else {}
    completed_at = latest_time.get("completed") if isinstance(latest_time, dict) else None
    finish_reason = str(latest_info.get("finish") or "").lower() if isinstance(latest_info, dict) else ""
    runtime_state = statuses.get(session_id, {}) if isinstance(statuses, dict) else {}
    runtime_state = runtime_state.get("type", "unknown") if isinstance(runtime_state, dict) else runtime_state
    message_state = "idle" if current_turn and completed_at and finish_reason in {"stop", "end_turn"} else runtime_state
    return {
        "ok": True,
        "alias": alias,
        "session": session_id,
        "working_directory": session.get("directory"),
        # /session/status can report a stale project-wide busy bit for sessions
        # whose latest turn is complete. Prefer completion on this exact
        # session's most recent message; use runtime status only when there is
        # no completion evidence.
        "state": message_state,
        "recent_action": _recent_action(parts),
        "waiting_for_input": (
            _message_requests_input([latest_assistant]) if current_turn and not completed_at else False
        ),
    }


async def _opencode_output(request: ToolExecutionRequest) -> dict[str, Any]:
    args = request.arguments or {}
    alias = str(args.get("alias") or "coder").strip()
    limit = str(max(1, min(int(args.get("limit") or 5), 25)))
    session_config = _session_config(alias)
    if not session_config:
        return {"ok": False, "error": f"Unknown OpenCode session alias: {alias}"}
    session_id = session_config["session"]
    return {
        "ok": True,
        "session": session_id,
        "messages": _request(
            "GET",
            f"/session/{session_id}/message",
            query={"limit": limit},
            base_url=session_config.get("base_url"),
            username=session_config.get("username"),
            password_file=session_config.get("password_file"),
        ),
    }


async def _opencode_stop(request: ToolExecutionRequest) -> dict[str, Any]:
    args = request.arguments or {}
    alias = str(args.get("alias") or "coder").strip()
    session_config = _session_config(alias)
    if not session_config:
        return {"ok": False, "error": f"Unknown OpenCode session alias: {alias}"}
    session_id = session_config["session"]
    return {
        "ok": True,
        "session": session_id,
        "aborted": _request(
            "POST",
            f"/session/{session_id}/abort",
            base_url=session_config.get("base_url"),
            username=session_config.get("username"),
            password_file=session_config.get("password_file"),
        ),
    }


def register_opencode_tools(registry: ToolRegistry) -> None:
    for definition, implementation in (
        (
            ToolDefinition(
                name="opencode_start",
                description="Start or register an OpenCode coding session for a specific repository or worktree.",
                input_schema={"type": "object", "required": ["alias"], "properties": {"alias": {"type": "string"}, "directory": {"type": "string"}}},
                output_schema={"type": "object", "properties": {}},
                risk_level=ToolRiskLevel.CONTROLLED_WRITE,
                host_service="opencode",
                required_permission="coding.execute",
                tags=["opencode", "coding", "session"],
            ),
            _opencode_start,
        ),
        (
            ToolDefinition(
                name="opencode_send",
                description="Send a natural-language coding prompt to an OpenCode session, starting it first if needed.",
                input_schema={
                    "type": "object",
                    "required": ["prompt"],
                    "properties": {
                        "alias": {"type": "string"},
                        "prompt": {"type": "string"},
                        "directory": {"type": "string"},
                        "timeout_seconds": {"type": "number"},
                    },
                },
                output_schema={"type": "object", "properties": {}},
                risk_level=ToolRiskLevel.CONTROLLED_WRITE,
                host_service="opencode",
                required_permission="coding.execute",
                tags=["opencode", "coding", "agent"],
            ),
            _opencode_send,
        ),
        (
            ToolDefinition(
                name="opencode_shell",
                description="Run a shell command through an existing OpenCode session and return structured tool output.",
                input_schema={"type": "object", "required": ["alias", "command"], "properties": {"alias": {"type": "string"}, "command": {"type": "string"}}},
                output_schema={"type": "object", "properties": {}},
                risk_level=ToolRiskLevel.CONTROLLED_WRITE,
                host_service="opencode",
                required_permission="coding.execute",
                tags=["opencode", "coding", "shell"],
            ),
            _opencode_shell,
        ),
        (
            ToolDefinition(
                name="opencode_status",
                description="Return OpenCode session state, working directory, and most recent tool action.",
                input_schema={"type": "object", "required": ["alias"], "properties": {"alias": {"type": "string"}}},
                output_schema={"type": "object", "properties": {}},
                risk_level=ToolRiskLevel.READ_ONLY,
                host_service="opencode",
                tags=["opencode", "coding", "status"],
            ),
            _opencode_status,
        ),
        (
            ToolDefinition(
                name="opencode_output",
                description="Return recent OpenCode messages and tool output for a session.",
                input_schema={"type": "object", "required": ["alias"], "properties": {"alias": {"type": "string"}, "limit": {"type": "integer"}}},
                output_schema={"type": "object", "properties": {}},
                risk_level=ToolRiskLevel.READ_ONLY,
                host_service="opencode",
                tags=["opencode", "coding", "output"],
            ),
            _opencode_output,
        ),
        (
            ToolDefinition(
                name="opencode_stop",
                description="Abort current work in an OpenCode session.",
                input_schema={"type": "object", "required": ["alias"], "properties": {"alias": {"type": "string"}}},
                output_schema={"type": "object", "properties": {}},
                risk_level=ToolRiskLevel.CONTROLLED_WRITE,
                host_service="opencode",
                required_permission="coding.execute",
                tags=["opencode", "coding", "stop"],
            ),
            _opencode_stop,
        ),
    ):
        if registry.get_tool(definition.name) is None:
            registry.register(definition, implementation)
