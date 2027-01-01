#!/usr/bin/env python3
"""Send one non-streaming Cloyd prompt and print bounded response metrics."""

from __future__ import annotations

import json
import sys
import time
import urllib.request
from pathlib import Path


def main() -> None:
    prompt = " ".join(sys.argv[1:]).strip() or "Reply with exactly READY. Do not use tools."
    key = (Path.home() / ".freyja/open-webui-api-key").read_text().strip()
    payload = {
        "model": "agent/cloyd-gibbler",
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
    }
    request = urllib.request.Request(
        "http://127.0.0.1:3001/api/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    started = time.monotonic()
    with urllib.request.urlopen(request, timeout=180) as response:
        result = json.load(response)
    message = result.get("choices", [{}])[0].get("message", {})
    print(
        json.dumps(
            {
                "seconds": round(time.monotonic() - started, 3),
                "content": message.get("content"),
                "tool_calls": message.get("tool_calls"),
                "usage": result.get("usage"),
            }
        )
    )


if __name__ == "__main__":
    main()
