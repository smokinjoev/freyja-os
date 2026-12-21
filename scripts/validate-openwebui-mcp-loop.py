#!/usr/bin/env python3
"""Exercise Cloyd's Open WebUI tool loop through the Vulcan MCP connector."""

from __future__ import annotations

import argparse
import json
import time
import urllib.request
from pathlib import Path
from typing import Any


CHAT_URL = "http://127.0.0.1:3001/api/chat/completions"
MCP_URL = "http://127.0.0.1:3001/api/v1/mcp/freyja-vulcan"
PREFIX = "freyja-vulcan_"


def post(url: str, api_key: str, payload: dict[str, Any], timeout: int) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def mcp_name(provider_name: str) -> str:
    if provider_name == "search_tools":
        return "tools.search"
    suffix = provider_name.removeprefix(PREFIX)
    return {"tools_search": "tools.search", "tools_call": "tools.call", "tools_profile": "tools.profile"}.get(
        suffix, suffix
    )


def run(prompt: str, max_steps: int = 6) -> dict[str, Any]:
    api_key = (Path.home() / ".freyja/open-webui-api-key").read_text().strip()
    messages: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
    started = time.monotonic()
    steps = []
    total_prompt_tokens = 0
    total_completion_tokens = 0
    for index in range(max_steps):
        response = post(
            CHAT_URL,
            api_key,
            {"model": "agent/cloyd-gibbler", "messages": messages, "stream": False},
            240,
        )
        usage = response.get("usage") or {}
        total_prompt_tokens += int(usage.get("prompt_tokens") or 0)
        total_completion_tokens += int(usage.get("completion_tokens") or 0)
        message = response.get("choices", [{}])[0].get("message", {})
        tool_calls = message.get("tool_calls") or []
        if not tool_calls:
            return {
                "ok": True,
                "answer": message.get("content", ""),
                "steps": steps,
                "latency_seconds": round(time.monotonic() - started, 3),
                "prompt_tokens_total": total_prompt_tokens,
                "completion_tokens_total": total_completion_tokens,
            }
        messages.append(message)
        for call in tool_calls:
            function = call.get("function") or {}
            provider_name = str(function.get("name") or "")
            arguments = json.loads(function.get("arguments") or "{}")
            actual_name = mcp_name(provider_name)
            if provider_name == "call_tool":
                entries = arguments.get("calls") or []
                if entries:
                    entry = entries[0]
                    actual_name = "tools.call"
                    arguments = {
                        "tool": entry.get("tool_name", ""),
                        "arguments_json": entry.get("params", "{}"),
                    }
            mcp_result = post(
                MCP_URL,
                api_key,
                {"jsonrpc": "2.0", "id": index + 1, "method": "tools/call", "params": {"name": actual_name, "arguments": arguments}},
                960,
            )
            result = mcp_result.get("result") or {}
            text_parts = [item.get("text", "") for item in result.get("content", []) if item.get("type") == "text"]
            text = "\n".join(part for part in text_parts if part)
            steps.append(
                {
                    "provider_tool": provider_name,
                    "mcp_tool": actual_name,
                    "arguments": arguments,
                    "is_error": bool(result.get("isError")),
                    "result_text": text[:2000],
                    "binary_content_types": [
                        item.get("type") for item in result.get("content", []) if item.get("type") != "text"
                    ],
                }
            )
            messages.append({"role": "tool", "tool_call_id": call.get("id"), "content": text or "Tool completed."})
    return {
        "ok": False,
        "error": "tool loop exceeded max_steps",
        "steps": steps,
        "latency_seconds": round(time.monotonic() - started, 3),
        "prompt_tokens_total": total_prompt_tokens,
        "completion_tokens_total": total_completion_tokens,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("prompt")
    parser.add_argument("--output")
    args = parser.parse_args()
    result = run(args.prompt)
    rendered = json.dumps(result, indent=2)
    if args.output:
        Path(args.output).write_text(rendered + "\n")
    print(rendered)


if __name__ == "__main__":
    main()
