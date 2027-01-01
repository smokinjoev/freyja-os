"""Persistent sender-domain blocks and Gmail Spam enforcement over IMAP."""

from __future__ import annotations

import imaplib
import re
import sqlite3
from datetime import UTC, datetime
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
from pathlib import Path

_DOMAIN_RE = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}\Z", re.I)


def normalize_domain(value: str) -> str:
    raw = value.strip().lower().rstrip(".")
    if raw.startswith("@"):
        raw = raw[1:]
    try:
        domain = raw.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ValueError("Enter a valid sender domain.") from exc
    if not _DOMAIN_RE.fullmatch(domain):
        raise ValueError("Enter a domain such as example.com, without a wildcard.")
    return domain


class GmailBlocklistStore:
    def __init__(self, path: str) -> None:
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS blocked_sender_domains (
                    domain TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT ''
                )"""
            )

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10)
        db.execute("PRAGMA busy_timeout=10000")
        return db

    def add(self, domain: str, reason: str = "") -> bool:
        domain = normalize_domain(domain)
        with self._connect() as db:
            cursor = db.execute(
                "INSERT OR IGNORE INTO blocked_sender_domains(domain, created_at, reason) VALUES (?, ?, ?)",
                (domain, datetime.now(UTC).isoformat(), reason[:500]),
            )
        return cursor.rowcount == 1

    def list_domains(self) -> list[str]:
        with self._connect() as db:
            rows = db.execute("SELECT domain FROM blocked_sender_domains ORDER BY domain").fetchall()
        return [str(row[0]) for row in rows]


class GmailDomainBlockActions:
    """Move exact-domain messages from Inbox to Spam; never delete mail."""

    def __init__(self, *, host: str, port: int, username: str, password: str) -> None:
        self.host, self.port = host, port
        self.username, self.password = username, password

    def move_domain_to_spam(self, value: str) -> int:
        domain = normalize_domain(value)
        if not self.username or not self.password:
            raise ValueError("Gmail IMAP credentials are not configured.")
        client = imaplib.IMAP4_SSL(self.host, self.port)
        moved = 0
        try:
            client.login(self.username, self.password)
            status, _ = client.select("INBOX", readonly=False)
            if status != "OK":
                raise RuntimeError("Could not open the Gmail inbox.")
            query = '"from:' + domain + ' in:inbox"'
            status, data = client.uid("search", None, "X-GM-RAW", query)
            if status != "OK":
                raise RuntimeError("Gmail could not search the sender domain.")
            uids = data[0].split() if data and data[0] else []
            for uid in uids:
                status, payload = client.uid("fetch", uid, "(BODY.PEEK[HEADER.FIELDS (FROM)])")
                if status != "OK" or not payload:
                    continue
                raw = next((part[1] for part in payload if isinstance(part, tuple) and isinstance(part[1], bytes)), b"")
                if not raw:
                    continue
                message = BytesParser(policy=policy.default).parsebytes(raw)
                _, address = parseaddr(str(message.get("From", "")))
                sender_domain = address.rsplit("@", 1)[-1].lower().rstrip(".") if "@" in address else ""
                if sender_domain != domain:
                    continue
                status, _ = client.uid("store", uid, "+X-GM-LABELS", r"(\Spam)")
                if status != "OK":
                    raise RuntimeError("Gmail did not accept a Spam move.")
                moved += 1
            return moved
        finally:
            try:
                client.close()
            except (imaplib.IMAP4.error, OSError):
                pass
            try:
                client.logout()
            except (imaplib.IMAP4.error, OSError):
                pass
