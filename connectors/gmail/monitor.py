from __future__ import annotations

import argparse
import json
import time

from connectors.gmail.config import settings
from connectors.gmail.blocklist import GmailBlocklistStore, GmailDomainBlockActions
from connectors.gmail.reminders import EmailReminderScanner, GmailInboxActions, ImapGmailInbox, OllamaReminderClassifier, ReminderExtractor, ReminderStore


def scan_once() -> dict[str, object]:
    if not settings.gmail_inbox_monitor_enabled:
        raise RuntimeError("GMAIL_INBOX_MONITOR_ENABLED is false")
    blocked_domains = GmailBlocklistStore(settings.gmail_reminder_store_path).list_domains()
    moved_by_domain: dict[str, int] = {}
    if blocked_domains and settings.gmail_inbox_actions_enabled:
        actions = GmailDomainBlockActions(
            host=settings.gmail_imap_host,
            port=settings.gmail_imap_port,
            username=settings.gmail_imap_username,
            password=settings.gmail_inbox_password,
        )
        for domain in blocked_domains:
            try:
                moved_by_domain[domain] = actions.move_domain_to_spam(domain)
            except Exception as exc:
                moved_by_domain[domain] = -1
                print(json.dumps({"event": "gmail_domain_block_failed", "domain": domain, "error": type(exc).__name__}), flush=True)
    source = ImapGmailInbox(
        host=settings.gmail_imap_host,
        port=settings.gmail_imap_port,
        username=settings.gmail_imap_username,
        password=settings.gmail_inbox_password,
        folder=settings.gmail_inbox_folder,
    )
    junk_action = None
    if settings.gmail_inbox_actions_enabled:
        junk_action = GmailInboxActions(
            host=settings.gmail_imap_host,
            port=settings.gmail_imap_port,
            username=settings.gmail_imap_username,
            password=settings.gmail_inbox_password,
        )
    scanner = EmailReminderScanner(
        source,
        ReminderStore(settings.gmail_reminder_store_path),
        ReminderExtractor(classifier=OllamaReminderClassifier()),
        junk_action=junk_action,
    )
    result = scanner.scan(
        lookback_days=settings.gmail_inbox_lookback_days,
        limit=settings.gmail_inbox_max_messages,
        unread_only=settings.gmail_inbox_unread_only,
    )
    result["blocked_domains_checked"] = len(blocked_domains)
    result["messages_moved_to_spam"] = sum(count for count in moved_by_domain.values() if count > 0)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan Gmail for reminder candidates.")
    parser.add_argument("--watch", action="store_true", help="Repeat at the configured interval.")
    args = parser.parse_args(argv)
    while True:
        print(json.dumps(scan_once(), sort_keys=True), flush=True)
        if not args.watch:
            return 0
        time.sleep(max(60, settings.gmail_inbox_poll_interval_seconds))


if __name__ == "__main__":
    raise SystemExit(main())
