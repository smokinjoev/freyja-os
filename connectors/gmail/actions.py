"""Narrow, exact-message Gmail writes; never delete or operate on threads."""

from __future__ import annotations

import imaplib
import re
from email import policy
from email.parser import BytesParser


class GmailInboxActionError(RuntimeError):
    """Safe public failure, without server responses or credentials."""


def _rfc_message_id(value: str) -> str:
    # The reminder scanner historically removed the surrounding angle brackets.
    # Reject UID fallbacks, header/search injection and malformed IDs, fail closed.
    value = value.strip()
    if value.startswith("<") and value.endswith(">"):
        value = value[1:-1]
    if not value.isascii() or not re.fullmatch(r'[^\s<>@"\\\x00-\x1f\x7f]+@[^\s<>@"\\\x00-\x1f\x7f]+', value):
        raise GmailInboxActionError("An exact RFC Message-ID is required.")
    return f"<{value}>"


class GmailInboxActions:
    def __init__(self, *, host: str, port: int, username: str, password: str) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password

    def move_to_spam(self, message_id: str) -> tuple[bool, str]:
        try:
            self.mark_junk(message_id)
        except GmailInboxActionError as exc:
            return False, str(exc)
        return True, ""

    def mark_junk(self, message_id: str) -> None:
        """Add Gmail's Spam label to one verified INBOX UID, or refuse."""
        target = _rfc_message_id(message_id)
        if not self.username or not self.password:
            raise GmailInboxActionError("Gmail inbox actions are not configured.")
        client = None
        try:
            client = imaplib.IMAP4_SSL(self.host, self.port, timeout=10)
            client.login(self.username, self.password)
            status, capabilities = client.capability()
            if status != "OK" or b"X-GM-EXT-1" not in b" ".join(capabilities or []).upper().split():
                raise GmailInboxActionError("Gmail label support is unavailable.")
            status, _ = client.select("INBOX", readonly=False)
            if status != "OK":
                raise GmailInboxActionError("Could not open the Gmail inbox.")
            status, data = client.uid("search", None, "HEADER", "Message-ID", f'"{target}"')
            if status != "OK" or not data or not isinstance(data[0], bytes):
                raise GmailInboxActionError("Gmail message lookup failed.")
            uids = list(dict.fromkeys(data[0].split()))
            if len(uids) > 200 or any(not uid.isdigit() for uid in uids):
                raise GmailInboxActionError("Gmail message lookup is ambiguous.")
            matches = []
            for uid in uids:
                status, payload = client.uid("fetch", uid, "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])")
                if status != "OK":
                    raise GmailInboxActionError("Could not verify the Gmail Message-ID.")
                headers = [part[1] for part in payload or [] if isinstance(part, tuple) and isinstance(part[1], bytes)]
                if len(headers) != 1:
                    raise GmailInboxActionError("Could not verify the Gmail Message-ID.")
                parsed = BytesParser(policy=policy.default).parsebytes(headers[0])
                # IMAP HEADER search is a substring search. Verify the complete,
                # case-sensitive value, including rejecting duplicate headers.
                ids = [str(value).strip() for value in parsed.get_all("Message-ID", [])]
                if ids == [target]:
                    matches.append(uid)
            if len(matches) != 1:
                raise GmailInboxActionError("Exactly one matching Gmail inbox message is required.")
            status, data = client.uid("store", matches[0], "+X-GM-LABELS", r"(\Spam)")
            if status != "OK":
                raise GmailInboxActionError("Gmail did not confirm the Spam action.")
            # STORE may return OK for a UID that vanished concurrently. Require
            # its untagged label response before dismissing the local reminder.
            confirmed = any(
                isinstance(item, bytes)
                and re.search(rb"\bUID\s+" + matches[0] + rb"\b", item)
                and re.search(rb"X-GM-LABELS\s+\([^)]*\\Spam(?:\s|\))", item)
                for item in data or []
            )
            if not confirmed:
                raise GmailInboxActionError("Gmail Spam status is unconfirmed; the reminder remains pending.")
        except GmailInboxActionError:
            raise
        except Exception:
            raise GmailInboxActionError("Gmail inbox action failed; the reminder remains pending.") from None
        finally:
            if client is not None:
                try:
                    # CLOSE can expunge messages already marked Deleted by other
                    # clients. LOGOUT alone avoids that unrelated side effect.
                    client.logout()
                except Exception:
                    pass
