#!/usr/bin/env python3
"""Private LobeHub-to-Vulcan MCP identity proxy.

LobeHub connects to one agent-scoped URL without storing a bearer credential.
This service reads the existing identity-token bundle on Atlas and injects only
the credential assigned to that URL. It must remain on a private container
network and must never be published on a host interface.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route


IDENTITY_KEYS = {
    "agent-47": "agent47",
    "benedict": "benedict",
    "cloyd": "cloyd",
    "freyja": "freyja-joe",
    "jenna": "jenna",
}


def load_tokens() -> dict[str, str]:
    path = Path(
        os.environ.get(
            "LOBEHUB_MCP_TOKEN_FILE",
            "/run/secrets/vulcan-mcp-client-tokens.json",
        )
    )
    data = json.loads(path.read_text())
    librechat = data.get("librechat", {})
    tokens = {
        identity: librechat.get(token_key, "")
        for identity, token_key in IDENTITY_KEYS.items()
    }
    missing = sorted(identity for identity, token in tokens.items() if not token)
    if missing:
        raise RuntimeError(f"Missing MCP credentials for: {', '.join(missing)}")
    return tokens


TOKENS = load_tokens()
TARGET = os.environ.get(
    "LOBEHUB_MCP_TARGET",
    "http://100.94.80.21:8770/mcp",
)
CLIENT = httpx.AsyncClient(timeout=httpx.Timeout(60.0, read=None))


async def healthz(_: Request) -> JSONResponse:
    return JSONResponse(
        {
            "ok": True,
            "service": "lobehub-mcp-identity-proxy",
            "identities": sorted(TOKENS),
        }
    )


async def proxy(request: Request) -> StreamingResponse | JSONResponse:
    identity = request.path_params["identity"]
    token = TOKENS.get(identity)
    if token is None:
        return JSONResponse({"error": "unknown_identity"}, status_code=404)

    headers = {
        key: value
        for key, value in request.headers.items()
        if key.lower() not in {"authorization", "content-length", "host"}
    }
    headers["authorization"] = f"Bearer {token}"
    upstream_request = CLIENT.build_request(
        request.method,
        TARGET,
        headers=headers,
        content=await request.body(),
    )
    upstream = await CLIENT.send(upstream_request, stream=True)
    response_headers = {
        key: value
        for key, value in upstream.headers.items()
        if key.lower() not in {"content-encoding", "content-length", "transfer-encoding"}
    }
    return StreamingResponse(
        upstream.aiter_raw(),
        status_code=upstream.status_code,
        headers=response_headers,
        background=BackgroundTask(upstream.aclose),
    )


app = Starlette(
    routes=[
        Route("/healthz", healthz, methods=["GET"]),
        Route("/mcp/{identity}", proxy, methods=["GET", "POST", "DELETE"]),
    ]
)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host=os.environ.get("LOBEHUB_MCP_PROXY_HOST", "0.0.0.0"),
        port=int(os.environ.get("LOBEHUB_MCP_PROXY_PORT", "8789")),
    )
