#!/usr/bin/env python3
"""One-time, private OAuth setup page for Freyja's Google Calendar account."""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import os
import secrets
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
USERINFO_ENDPOINT = "https://openidconnect.googleapis.com/v1/userinfo"
CALENDAR_LIST_ENDPOINT = "https://www.googleapis.com/calendar/v3/users/me/calendarList"
SCOPES = "openid email https://www.googleapis.com/auth/calendar"


def post_form(url: str, values: dict[str, str]) -> dict:
    data = urllib.parse.urlencode(values).encode()
    request = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def get_json(url: str, access_token: str) -> dict:
    request = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {access_token}"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def atomic_private_json(path: Path, value: dict) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2)
        stream.write("\n")
    os.chmod(temporary, 0o600)
    temporary.replace(path)
    os.chmod(path, 0o600)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--client", required=True, type=Path)
    parser.add_argument("--token", required=True, type=Path)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--public-host", required=True)
    parser.add_argument("--port", default=8766, type=int)
    parser.add_argument("--expected-email")
    args = parser.parse_args()

    client_doc = json.loads(args.client.read_text(encoding="utf-8"))
    client = client_doc.get("installed")
    if not client:
        raise SystemExit("Expected an installed/desktop OAuth client")

    setup_token = secrets.token_urlsafe(24)
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()
    ).rstrip(b"=").decode()
    redirect_uri = "http://localhost"
    auth_url = AUTH_ENDPOINT + "?" + urllib.parse.urlencode(
        {
            "client_id": client["client_id"],
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": SCOPES,
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "true",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            **({"login_hint": args.expected_email} if args.expected_email else {}),
        }
    )
    route = f"/setup/{setup_token}"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *values: object) -> None:
            return

        def send_page(self, status: int, body: str) -> None:
            payload = ("<!doctype html><meta name=viewport content='width=device-width'>"
                       "<style>body{font:18px system-ui;max-width:700px;margin:40px auto;padding:20px}"
                       "input{box-sizing:border-box;width:100%;padding:12px;margin:12px 0}"
                       "button,a.button{display:inline-block;padding:12px 18px;background:#7057d9;color:white;"
                       "border:0;border-radius:8px;text-decoration:none}</style>" + body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self) -> None:
            if self.path != route:
                self.send_page(404, "<h1>Not found</h1>")
                return
            self.send_page(200, f"""
                <h1>Connect Freyja to Google Calendar</h1>
                <p>First, authorize a Google account that can edit the <b>Family</b> calendar.</p>
                <p><a class=button href="{html.escape(auth_url, quote=True)}">Authorize Google Calendar</a></p>
                <p>Safari will eventually show that it cannot open <b>localhost</b>. That is expected.
                Copy the complete URL from Safari's address bar, return here, and paste it below.</p>
                <form method=post action="{route}">
                  <input name=callback required placeholder="http://localhost/?state=...&amp;code=...">
                  <button type=submit>Finish connection</button>
                </form>
            """)

        def do_POST(self) -> None:
            if self.path != route:
                self.send_page(404, "<h1>Not found</h1>")
                return
            try:
                size = min(int(self.headers.get("Content-Length", "0")), 16384)
                form = urllib.parse.parse_qs(self.rfile.read(size).decode())
                callback = form.get("callback", [""])[0].strip()
                query = urllib.parse.parse_qs(urllib.parse.urlparse(callback).query)
                if query.get("state", [""])[0] != state:
                    raise ValueError("The authorization state did not match. Please start again.")
                code = query.get("code", [""])[0]
                if not code:
                    error = query.get("error", ["No authorization code was present."])[0]
                    raise ValueError(error)
                token = post_form(TOKEN_ENDPOINT, {
                    "client_id": client["client_id"],
                    "client_secret": client["client_secret"],
                    "code": code,
                    "code_verifier": verifier,
                    "grant_type": "authorization_code",
                    "redirect_uri": redirect_uri,
                })
                if not token.get("refresh_token"):
                    raise ValueError("Google did not return a refresh token. Please authorize again.")
                user = get_json(USERINFO_ENDPOINT, token["access_token"])
                if args.expected_email and user.get("email", "").lower() != args.expected_email.lower():
                    raise ValueError(f"Authorized {user.get('email', 'an unknown account')}; expected {args.expected_email}.")
                calendars = get_json(CALENDAR_LIST_ENDPOINT, token["access_token"])
                family = [item for item in calendars.get("items", []) if item.get("summary") == "Family"]
                if not family:
                    raise ValueError("The account is connected, but its calendar list does not contain Family.")
                saved = dict(token)
                saved.update({
                    "obtained_at": int(time.time()),
                    "email": user["email"],
                    "family_calendar_id": family[0]["id"],
                })
                atomic_private_json(args.token, saved)
                self.send_page(200, "<h1>Connected</h1><p>Freyja can now access the Family calendar. You may close this tab.</p>")
                threading.Thread(target=self.server.shutdown, daemon=True).start()
            except Exception as exc:
                self.send_page(400, f"<h1>Could not connect</h1><p>{html.escape(str(exc))}</p><p>Go back and try again.</p>")

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"SETUP_URL=http://{args.public_host}:{args.port}{route}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
