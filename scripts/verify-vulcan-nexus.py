#!/usr/bin/env python3
"""Authenticated Nexus smoke test; never prints credentials or arbitrary responses."""
import argparse
import json
import pathlib
import sys
import time
import urllib.error
import urllib.request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:3939")
    parser.add_argument("--token-file", type=pathlib.Path,
                        default=pathlib.Path.home() / ".config/freyja/msty-nexus-token")
    parser.add_argument("--model", default="@preset/freyja-fast-local")
    parser.add_argument("--timeout", type=float, default=180)
    args = parser.parse_args()
    token = args.token_file.read_text().strip()
    if not token:
        raise ValueError("Empty token file")
    base = args.base_url.rstrip("/")
    # Avoid environment proxies: these are private inference endpoints.
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(path, credential, body=None):
        headers = {"Content-Type": "application/json"}
        if credential:
            headers["Authorization"] = "Bearer " + credential
        req = urllib.request.Request(base + path, headers=headers,
                                     data=json.dumps(body).encode() if body is not None else None)
        with client.open(req, timeout=args.timeout) as response:
            return json.load(response)

    protected_requests = (
        ("/v1/models", None),
        ("/v1/chat/completions", {
            "model": args.model,
            "messages": [{"role": "user", "content": "Synthetic authorization test"}],
            "max_tokens": 1, "stream": False,
        }),
    )
    for path, body in protected_requests:
        for credential in (None, "deliberately-invalid-smoke-test-token"):
            try:
                request(path, credential, body)
            except urllib.error.HTTPError as exc:
                if exc.code != 401:
                    raise RuntimeError("Unexpected authentication rejection status") from None
            else:
                raise RuntimeError("Nexus accepted an unauthenticated or invalid-token request")
    models = request("/v1/models", token)["data"]
    if args.model not in {model["id"] for model in models}:
        raise RuntimeError("Requested model is absent from authenticated catalog")
    start = time.monotonic()
    result = request("/v1/chat/completions", token, {
        "model": args.model,
        "messages": [{"role": "user", "content": "Reply with exactly VULCAN_READY"}],
        "max_tokens": 24, "temperature": 0, "stream": False,
    })
    if result["choices"][0]["message"]["content"].strip() != "VULCAN_READY":
        raise RuntimeError("Inference returned an unexpected smoke-test response")
    print(json.dumps({"status": "PASS", "authentication": "missing and invalid tokens rejected for catalog and inference",
                      "catalog_entries": len(models), "requested_model": args.model,
                      "resolved_model": result.get("model"),
                      "elapsed_seconds": round(time.monotonic() - start, 3),
                      "response": "VULCAN_READY", "usage": result.get("usage")}))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Exception bodies and HTTP response bodies can contain credentials or private data.
        print("FAIL: " + type(exc).__name__, file=sys.stderr)
        sys.exit(1)
