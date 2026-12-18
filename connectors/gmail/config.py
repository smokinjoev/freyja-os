from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict

from connectors.messaging import AuthorizedSender, parse_allowed_senders


class GmailSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    gmail_enabled: bool = False
    gmail_identity: str = ""
    gmail_allowed_senders: str = ""
    gmail_max_message_chars: int = 12000
    gmail_request_timeout_seconds: float = 120.0
    gmail_inbox_monitor_enabled: bool = False
    gmail_inbox_owner: str = "joe"
    gmail_imap_host: str = "imap.gmail.com"
    gmail_imap_port: int = 993
    gmail_imap_username: str = ""
    gmail_imap_app_password: str = ""
    gmail_inbox_folder: str = "INBOX"
    gmail_inbox_lookback_days: int = 7
    gmail_inbox_max_messages: int = 100
    gmail_inbox_unread_only: bool = False
    gmail_inbox_poll_interval_seconds: int = 900
    gmail_reminder_store_path: str = "data/gmail-reminders.sqlite3"
    # Moving a message to Spam is deliberately opt-in.  It uses the same
    # dedicated IMAP account as the reminder scanner and never deletes mail.
    gmail_inbox_actions_enabled: bool = False
    freyja_director_url: str = "http://127.0.0.1:8000"
    freyja_connector_token: str = ""

    @property
    def allowed_sender_set(self) -> set[str]:
        return set(self.allowed_sender_identities)

    @property
    def allowed_sender_identities(self) -> dict[str, AuthorizedSender]:
        return parse_allowed_senders(self.gmail_allowed_senders, "gmail")


settings = GmailSettings()
