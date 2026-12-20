import http.client
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

from gateway import load_members, make_handler


class GatewayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler({
            "member@example.com": {"name": "Member", "role": "family"},
            "admin@example.com": {"name": "Admin", "role": "admin"},
        }))
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def request(self, path, login=None):
        conn = http.client.HTTPConnection(*self.server.server_address)
        headers = {"Tailscale-User-Login": login} if login else {}
        conn.request("GET", path, headers=headers)
        response = conn.getresponse()
        result = response.status, response.read(), response.getheader("Cache-Control")
        conn.close()
        return result

    def test_denies_unknown_and_missing(self):
        for login in (None, "unknown@example.com"):
            for path in ("/", "/api/session"):
                self.assertEqual(self.request(path, login)[0], 403)

    def test_identity_and_page(self):
        status, body, cache = self.request("/api/session", "MEMBER@example.com")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"name": "Member", "role": "family"})
        self.assertEqual(cache, "no-store")
        self.assertIn(b"Family Home", self.request("/", "admin@example.com")[1])
        self.assertEqual(self.request("/other", "admin@example.com")[0], 404)

    def test_allowlist_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "members.json"
            path.write_text('{"A": {"name":"A","role":"admin"}, "a": {"name":"B","role":"family"}}')
            with self.assertRaises(ValueError):
                load_members(path)
            path.write_text('{"a": {"name":"A","role":"owner"}}')
            with self.assertRaises(ValueError):
                load_members(path)


if __name__ == "__main__":
    unittest.main()
