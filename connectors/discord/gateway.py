"""Private, text-only, final-only delegation to Freyja's Iris parent agent."""

from __future__ import annotations

import hashlib
import hmac
import logging
from typing import Final

import httpx

from .config import DiscordParentAgentSettings
from .models import DiscordInboundMessage, DiscordOutboundMessage

logger = logging.getLogger(__name__)
_SAFE_ERROR: Final = "Freyja could not process that private message. Please try again later."
_SUCCESS: Final = "FREYJA_DISCORD_PRIVATE_DELEGATION_OK"


class DiscordParentAgentGateway:
    """Enforce the Discord boundary before making one non-streaming Iris request.

    This adapter deliberately has no Discord REST or Gateway client.  A transport
    owns Discord authentication and hands it normalized messages; that separation
    prevents a Discord token from being present in the parent-agent process.
    """

    def __init__(self, settings: DiscordParentAgentSettings | None = None, *, client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings or DiscordParentAgentSettings()
        self._client = client

    @property
    def enabled(self) -> bool:
        return self.settings.discord_parent_agent_enabled and self.settings.configured

    def _reply(self, message: DiscordInboundMessage, content: str, *, success: bool = True) -> DiscordOutboundMessage:
        return DiscordOutboundMessage(channel_id=message.channel_id, reply_to_message_id=message.message_id, content=content, success=success)

    def _authorized(self, message: DiscordInboundMessage) -> bool:
        return (
            self.enabled
            and (not self.settings.discord_direct_messages_only or message.is_direct_message)
            and message.author_id in self.settings.allowed_user_id_set
            and message.author_id == self.settings.discord_parent_user_id
            and (not self.settings.discord_text_only or not (message.has_attachments or message.has_embeds or message.has_components))
            and bool(message.content.strip())
            and len(message.content) <= self.settings.discord_max_message_chars
        )

    def _headers_and_conversation(self, message: DiscordInboundMessage) -> tuple[dict[str, str], str]:
        digest = hashlib.sha256(message.channel_id.encode("utf-8")).hexdigest()[:32]
        conversation_id = f"discord:freyja:{digest}"
        return ({
            "authorization": f"Bearer {self.settings.discord_parent_agent_token}",
            "x-freyja-delivery-mode": "final-only",
            "x-freyja-content-mode": "text-only",
            "x-freyja-client-type": "agent",
            "x-freyja-client-subject": "agent:freyja",
            "x-freyja-account-owner": "person:family",
            "x-freyja-conversation-id": conversation_id,
        }, conversation_id)

    async def handle(self, message: DiscordInboundMessage) -> DiscordOutboundMessage | None:
        if not self._authorized(message):
            logger.info({"event": "discord_parent_agent_rejected", "message_id": message.message_id})
            return None
        headers, conversation_id = self._headers_and_conversation(message)
        payload = {"message": message.content.strip(), "conversation_id": conversation_id, "delivery_mode": "final-only", "content_mode": "text-only"}
        try:
            owns_client = self._client is None
            client = self._client or httpx.AsyncClient(timeout=self.settings.discord_request_timeout_seconds)
            try:
                response = await client.post(self.settings.discord_parent_agent_url.rstrip("/") + "/delegate", json=payload, headers=headers)
            finally:
                if owns_client:
                    await client.aclose()
            response.raise_for_status()
            data = response.json()
            # The parent agent is only allowed to yield its terminal text field.
            if set(data) != {"final"} or not isinstance(data["final"], str) or not data["final"].strip():
                raise ValueError("parent agent returned a non-final or non-text response")
            return self._reply(message, data["final"].strip())
        except Exception:
            logger.warning({"event": "discord_parent_agent_delivery_failed", "message_id": message.message_id})
            return self._reply(message, _SAFE_ERROR, success=False)


async def controlled_validation(gateway: DiscordParentAgentGateway) -> DiscordOutboundMessage:
    """Exercise the deterministic text-only private-delegation acceptance contract."""
    message = DiscordInboundMessage(message_id="controlled-validation", channel_id="private-validation", author_id=gateway.settings.discord_parent_user_id or 0, content="Return exactly " + _SUCCESS, is_direct_message=True)
    result = await gateway.handle(message)
    if result is None or not result.success or not hmac.compare_digest(result.content, _SUCCESS):
        raise RuntimeError("Discord parent-agent controlled validation failed")
    return result
