#!/usr/bin/env python3
"""Validate Cloyd through Open WebUI's native saved-chat tool loop."""

from __future__ import annotations

import argparse
import json
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any


def request_json(url: str, key: str, *, payload: dict[str, Any] | None = None, timeout: int = 300) -> Any:
    request = urllib.request.Request(
        url,
        data=None if payload is None else json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="GET" if payload is None else "POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()
        return json.loads(raw) if raw else None


def run(base_url: str, key: str, prompt: str, *, approve_tools: bool = False) -> dict[str, Any]:
    user_id = str(uuid.uuid4())
    assistant_id = str(uuid.uuid4())
    model = "agent/cloyd-gibbler"
    now = int(time.time())
    chat_payload = {
        "chat": {
            "title": "Freyja MCP native validation",
            "models": [model],
            "history": {
                "currentId": assistant_id,
                "messages": {
                    user_id: {
                        "id": user_id, "parentId": None, "childrenIds": [assistant_id],
                        "role": "user", "content": prompt, "models": [model], "timestamp": now,
                    },
                    assistant_id: {
                        "id": assistant_id, "parentId": user_id, "childrenIds": [],
                        "role": "assistant", "content": "", "model": model,
                        "done": False, "timestamp": now,
                    },
                },
            },
            "messages": [{"role": "user", "content": prompt}],
            "params": {"tool_approval_mode": "auto"},
        }
    }
    started = time.monotonic()
    chat = request_json(f"{base_url}/api/v1/chats/new", key, payload=chat_payload)
    chat_id = chat["id"]
    completion = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
        "chat_id": chat_id,
        "id": assistant_id,
        "parent_id": None,
        "user_message": chat_payload["chat"]["history"]["messages"][user_id],
        "session_id": f"freyja-mcp-validation:{uuid.uuid4()}",
        "background_tasks": {},
        "params": {"tool_approval_mode": "auto"},
    }
    request_json(f"{base_url}/api/chat/completions", key, payload=completion, timeout=1200)
    answer: dict[str, Any] = {}
    approved: set[str] = set()
    deadline = time.monotonic() + 1200
    while time.monotonic() < deadline:
        saved = request_json(f"{base_url}/api/v1/chats/{chat_id}", key)
        messages = ((saved.get("chat") or {}).get("history") or {}).get("messages") or {}
        answer = messages.get(assistant_id) or {}
        if answer.get("done") or answer.get("error"):
            break
        if approve_tools:
            for item in answer.get("output") or []:
                call_id = str(item.get("call_id") or item.get("id") or "")
                if item.get("type") == "function_call" and item.get("status") == "pending" and call_id not in approved:
                    request_json(
                        f"{base_url}/api/v1/chats/{chat_id}/messages/{assistant_id}/resolve",
                        key,
                        payload={"call_id": call_id, "action": "approve"},
                        timeout=1200,
                    )
                    approved.add(call_id)
                    break
        time.sleep(0.25)
    output = answer.get("output") or []
    calls = [item for item in output if item.get("type") == "function_call"]
    results = [item for item in output if item.get("type") == "function_call_output"]
    return {
        "chat_id": chat_id,
        "message_id": assistant_id,
        "done": answer.get("done"),
        "content": answer.get("content"),
        "error": answer.get("error"),
        "latency_seconds": round(time.monotonic() - started, 3),
        "tool_calls": [{"name": item.get("name"), "arguments": item.get("arguments"), "status": item.get("status")} for item in calls],
        "tool_results": [{"call_id": item.get("call_id"), "status": item.get("status"), "output": item.get("output")} for item in results],
        "usage": answer.get("usage"),
        "approved_call_ids": sorted(approved),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("prompt")
    parser.add_argument("--base-url", default="http://100.119.235.114:3001")
    parser.add_argument("--api-key-file", type=Path, default=Path.home() / ".freyja/open-webui-api-key")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--approve-tools", action="store_true", help="Approve each pending call as a UI user would.")
    args = parser.parse_args()
    result = run(
        args.base_url.rstrip("/"), args.api_key_file.read_text().strip(), args.prompt,
        approve_tools=args.approve_tools,
    )
    rendered = json.dumps(result, indent=2)
    if args.output:
        args.output.write_text(rendered + "\n")
    print(rendered)


if __name__ == "__main__":
    main()
