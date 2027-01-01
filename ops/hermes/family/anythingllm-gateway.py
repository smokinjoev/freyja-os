#!/usr/bin/env python3
"""Private OpenAI-compatible directory for the existing Hermes family profiles."""
import hmac
import json
import os
import shlex
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path("/home/joe/hermes-family")
TOKEN_FILE = Path("/home/joe/.config/hermes-family/anythingllm-gateway.token")
HOST = "100.119.235.114"
PORT = 8651
MAX_BODY = 16 * 1024 * 1024


def profiles():
    plans = json.loads((ROOT / "agents.private.json").read_text())
    result = {}
    for plan in plans:
        result[plan["slug"]] = (plan["base_url"], plan["api_key"], plan["model"])
    env = {}
    for line in (ROOT / "state/profiles/smith/.env").read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            if key == "API_SERVER_KEY":
                parts = shlex.split(value)
                env[key] = parts[0] if parts else ""
    result["smith"] = ("http://100.119.235.114:8650/p/smith/v1", env["API_SERVER_KEY"], "smith")
    expected = {"freyja", "cloyd", "benedict", "agent47", "jenna", "smith"}
    if set(result) != expected or any(not key for _, key, _ in result.values()):
        raise RuntimeError("Incomplete Hermes profile configuration")
    for url, _, _ in result.values():
        parsed = urlsplit(url)
        if parsed.scheme != "http" or parsed.hostname != HOST or parsed.port != 8650:
            raise RuntimeError("Unexpected Hermes upstream")
    return result


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *_):
        pass  # Chat bodies and credentials must never be logged.

    def reply(self, status, value):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        supplied = self.headers.get("Authorization", "")
        if not hmac.compare_digest(supplied.encode(), ("Bearer " + self.server.token).encode()):
            self.reply(401, {"error": "Unauthorized"})
            return False
        return True

    def do_GET(self):
        if not self.authorized():
            if self.path == "/v1/models":
                print("Model directory: unauthorized", flush=True)
            return
        if self.path != "/v1/models":
            self.reply(404, {"error": "Not found"})
            return
        print("Model directory: served", flush=True)
        self.reply(200, {"object": "list", "data": [
            {"id": name, "object": "model", "owned_by": "hermes-family"}
            for name in self.server.profiles
        ]})

    def do_POST(self):
        if not self.authorized():
            return
        if self.path != "/v1/chat/completions":
            self.reply(404, {"error": "Not found"})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_BODY:
                raise ValueError("Invalid request size")
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict) or body.get("model") not in self.server.profiles:
                raise ValueError("Unknown model")
            base, key, model = self.server.profiles[body["model"]]
            body["model"] = model
        except (ValueError, TypeError, KeyError):
            self.reply(400, {"error": "Invalid request or model"})
            return
        request = urllib.request.Request(
            base + "/chat/completions", data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
        )
        try:
            upstream = urllib.request.urlopen(request, timeout=1200)
        except urllib.error.HTTPError as exc:
            self.reply(exc.code, {"error": "Hermes rejected the request"})
            return
        except (OSError, urllib.error.URLError):
            self.reply(502, {"error": "Hermes is unavailable"})
            return
        with upstream:
            self.send_response(200)
            self.send_header("Content-Type", upstream.headers.get("Content-Type", "application/json"))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                while chunk := upstream.read1(65536):
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass


def main():
    token = TOKEN_FILE.read_text().strip()
    if len(token) < 32:
        raise RuntimeError("Gateway token is missing or too short")
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.token = token
    server.profiles = profiles()
    server.serve_forever()


if __name__ == "__main__":
    main()
