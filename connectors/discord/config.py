"""Configuration for the dedicated Discord parent-agent gateway."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

from freyja.config import settings as freyja_settings


class DiscordParentAgentSettings(BaseSettings):
    """Fail-closed settings for private, final-only Discord delegation."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    discord_parent_agent_enabled: bool = False
    discord_parent_agent_url: str = ""
    discord_parent_agent_token: str = ""
    discord_allowed_user_ids: str = ""
    discord_parent_user_id: int | None = None
    discord_direct_messages_only: bool = True
    discord_text_only: bool = True
    discord_final_only: bool = True
    discord_max_message_chars: int = 4000
    discord_request_timeout_seconds: float = 30.0
    discord_state_dir: str = str(Path(freyja_settings.telegram_state_dir).parent / "discord-parent-agent")

    # Freyja 6.2 standalone multi-agent transport. Entries bind a Discord
    # numeric account to a household owner, for example `joe=123,beth=456`.
    discord_enabled: bool = False
    discord_allowed_senders: str = ""
    discord_director_url: str = "http://127.0.0.1:8000"
    discord_connector_token: str = ""
    discord_bot_token: str = ""

    @property
    def transport_configured(self) -> bool:
        return self.discord_enabled and bool(self.discord_bot_token.strip()) and bool(self.discord_connector_token.strip())

    @property
    def allowed_sender_bindings(self) -> dict[int, str]:
        bindings: dict[int, str] = {}
        for entry in self.discord_allowed_senders.split(","):
            owner, separator, raw_id = entry.partition("=")
            if not separator:
                continue
            try:
                bindings[int(raw_id.strip())] = owner.strip().lower()
            except ValueError:
                continue
        return bindings

    @property
    def allowed_user_id_set(self) -> set[int]:
        values: set[int] = set()
        for entry in self.discord_allowed_user_ids.split(","):
            try:
                values.add(int(entry.strip()))
            except ValueError:
                continue
        return values

    @property
    def configured(self) -> bool:
        return bool(self.discord_parent_agent_url.strip() and self.discord_parent_agent_token.strip())
