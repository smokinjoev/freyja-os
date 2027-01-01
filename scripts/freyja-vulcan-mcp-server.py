#!/usr/bin/env python3
from __future__ import annotations

import json
import logging
import os
from typing import Any

import uvicorn
from mcp.server.fastmcp import FastMCP
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from freyja.vulcan_mcp import (
    GatewayConfig,
    GatewayIdentity,
    VulcanToolGateway,
    reset_request_identity,
    set_request_identity,
)

log = logging.getLogger("freyja.vulcan_mcp.auth")


class BearerAuthMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: Starlette, token: str, identities_json: str = "") -> None:
        super().__init__(app)
        self.identities: dict[str, GatewayIdentity] = {}
        self.user_identities: dict[str, dict[str, GatewayIdentity]] = {}
        if token:
            self.identities[token] = GatewayIdentity(actor="cloyd-gibbler")
        if identities_json:
            for credential, value in json.loads(identities_json).items():
                if "routes" in value:
                    self.user_identities[credential] = {
                        route: GatewayIdentity(**identity) for route, identity in value["routes"].items()
                    }
                elif "users" in value:
                    self.user_identities[credential] = {
                        user_id: GatewayIdentity(**identity) for user_id, identity in value["users"].items()
                    }
                else:
                    self.identities[credential] = GatewayIdentity(**value)

    async def dispatch(self, request: Request, call_next: Any) -> Any:
        if request.url.path == "/healthz":
            return await call_next(request)
        authorization = request.headers.get("authorization", "")
        credential = authorization.removeprefix("Bearer ") if authorization.startswith("Bearer ") else ""
        identity = self.identities.get(credential)
        if credential in self.user_identities:
            routes = self.user_identities[credential]
            user_id = request.headers.get("x-freyja-user-id", "")
            model_id = request.headers.get("x-freyja-agent-id", "")
            identity = routes.get(f"{user_id}|{model_id}") or routes.get(user_id)
        if identity is None:
            log.warning(
                "Rejected MCP credential (authorization_present=%s, credential_length=%d, user_route=%s)",
                bool(authorization),
                len(credential),
                bool(request.headers.get("x-freyja-user-id")),
            )
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        identity_token = set_request_identity(identity)
        try:
            return await call_next(request)
        finally:
            reset_request_identity(identity_token)


gateway = VulcanToolGateway(
    GatewayConfig(
        director_url=os.environ.get("FREYJA_VULCAN_MCP_DIRECTOR_URL", "http://127.0.0.1:8512"),
        coding_status_url=os.environ.get(
            "FREYJA_VULCAN_MCP_CODING_STATUS_URL",
            "http://100.115.228.56:8000/agent-runs/api/status",
        ),
        shadow_catalog_urls=tuple(
            url.strip()
            for url in os.environ.get("FREYJA_VULCAN_MCP_SHADOW_CATALOG_URLS", "").split(",")
            if url.strip()
        ),
        iris_director_url=os.environ.get("FREYJA_VULCAN_MCP_IRIS_DIRECTOR_URL", "http://100.115.228.56:8000"),
        federated_tool_prefixes=tuple(
            prefix.strip()
            for prefix in os.environ.get("FREYJA_VULCAN_MCP_FEDERATED_TOOL_PREFIXES", "").split(",")
            if prefix.strip()
        ),
        media_url=os.environ.get("FREYJA_VULCAN_MCP_MEDIA_URL", "http://100.94.80.21:8890"),
        home_memory_url=os.environ.get(
            "FREYJA_VULCAN_MCP_HOME_MEMORY_URL", "http://100.119.235.114:8500/freyja-home-memory"
        ),
        director_token=os.environ.get("FREYJA_CONNECTOR_TOKEN", ""),
        media_token=os.environ.get("MEDIA_API_KEY", ""),
        home_memory_token=os.environ.get("FREYJA_HOME_MEMORY_TOKEN", ""),
    )
)

mcp = FastMCP(
    "freyja-vulcan-tools",
    instructions=(
        "For any request that may need current data or an action, call tools.search first with the user's intent. "
        "Then call exactly one matching tool with tools.call. Never say a capability is unavailable before searching. "
        "If tools.call reports approval_required, ask the user and retry only after explicit confirmation. "
        "Do not call tools for ordinary conversation or timeless questions."
    ),
    host=os.environ.get("FREYJA_VULCAN_MCP_HOST", "100.94.80.21"),
    port=int(os.environ.get("FREYJA_VULCAN_MCP_PORT", "8770")),
    streamable_http_path="/mcp",
    stateless_http=True,
)


@mcp.tool(name="tools.search", description="Search all available Freyja tools and return only the most relevant schemas. Always use this before claiming a tool is unavailable.")
async def tools_search(query: str, category: str = "", limit: int = 3) -> str:
    return json.dumps(await gateway.search(query, category, limit), separators=(",", ":"), sort_keys=True)


@mcp.tool(name="tools.call", description="Invoke one tool returned by tools.search. Set confirmed=true only after the user explicitly confirms an approval-required action.")
async def tools_call(tool: str, arguments_json: str = "{}", confirmed: bool = False):
    try:
        arguments = json.loads(arguments_json or "{}")
    except json.JSONDecodeError as exc:
        return json.dumps({"ok": False, "error_code": "invalid_arguments", "error": f"arguments_json is invalid: {exc.msg}"})
    if not isinstance(arguments, dict):
        return json.dumps({"ok": False, "error_code": "invalid_arguments", "error": "arguments_json must encode an object."})
    return await gateway.call(tool, arguments, confirmed=confirmed)


@mcp.tool(name="tools.profile", description="Report the current agent, catalog size, sources, and tools requiring confirmation.")
async def tools_profile() -> str:
    return json.dumps(await gateway.profile(), separators=(",", ":"), sort_keys=True)


def app() -> Starlette:
    starlette = mcp.streamable_http_app()

    async def healthz(_: Request) -> JSONResponse:
        try:
            profile = await gateway.profile()
            return JSONResponse({"service": "freyja-vulcan-mcp", "transport": "streamable-http", **profile})
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"ok": False, "service": "freyja-vulcan-mcp", "error": type(exc).__name__}, status_code=503)

    starlette.routes.append(Route("/healthz", healthz, methods=["GET"]))
    starlette.add_middleware(
        BearerAuthMiddleware,
        token=os.environ.get("FREYJA_VULCAN_MCP_TOKEN", ""),
        identities_json=os.environ.get("FREYJA_VULCAN_MCP_IDENTITIES_JSON", ""),
    )
    return starlette


if __name__ == "__main__":
    uvicorn.run(
        app(),
        host=os.environ.get("FREYJA_VULCAN_MCP_HOST", "100.94.80.21"),
        port=int(os.environ.get("FREYJA_VULCAN_MCP_PORT", "8770")),
        log_level=os.environ.get("LOG_LEVEL", "info").lower(),
    )
