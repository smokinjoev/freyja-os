"""Family portal behind Tailscale Serve. Bind only to IPv4 loopback."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

PAGE = Path(__file__).with_name("gateway-index.html")


def load_members(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not data:
        raise ValueError("Members must be a nonempty object")
    members = {}
    for login, member in data.items():
        key = login.strip().casefold()
        if (not key or key in members or not isinstance(member, dict)
                or not isinstance(member.get("name"), str) or not member["name"].strip()
                or member.get("role") not in {"family", "admin"}):
            raise ValueError("Each member needs a unique login, name and family/admin role")
        members[key] = {"name": member["name"].strip(), "role": member["role"]}
    return members


def make_handler(members, page=PAGE):
    class Handler(BaseHTTPRequestHandler):
        server_version = "FamilyPortal"
        sys_version = ""

        def log_message(self, format, *args):
            # Avoid recording identities and request URLs.
            pass

        def respond(self, status, body, content_type):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            # Only trust this header when reached through the local Serve proxy.
            values = self.headers.get_all("Tailscale-User-Login", [])
            member = members.get(values[0].strip().casefold()) if len(values) == 1 else None
            if member is None:
                self.respond(403, b"Access denied. Connect with an approved Tailscale account and contact your family administrator.", "text/plain; charset=utf-8")
                return
            path = urlsplit(self.path).path
            if path == "/api/session":
                self.respond(200, json.dumps(member).encode(), "application/json")
            elif path in {"/", "/index.html"}:
                self.respond(200, Path(page).read_bytes(), "text/html; charset=utf-8")
            else:
                self.respond(404, b"Not found", "text/plain; charset=utf-8")

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--members", required=True, help="Private JSON allowlist")
    parser.add_argument("--port", type=int, default=9092)
    args = parser.parse_args()
    members = load_members(args.members)
    with ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(members)) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
