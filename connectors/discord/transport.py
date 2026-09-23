"""Discord.py transport for the disabled-by-default Freyja 6.2 DM gateway."""

from __future__ import annotations

import logging

from .config import DiscordParentAgentSettings
from .models import DiscordInboundMessage
from .multi_agent_gateway import DiscordMultiAgentGateway

logger = logging.getLogger(__name__)


def normalize_discord_message(message) -> DiscordInboundMessage:
    """Extract only the fields permitted by the text-only gateway boundary."""
    return DiscordInboundMessage(
        message_id=str(message.id),
        channel_id=str(message.channel.id),
        author_id=int(message.author.id),
        content=message.content or "",
        is_direct_message=message.guild is None,
        has_attachments=bool(message.attachments),
        has_embeds=bool(message.embeds),
        has_components=bool(getattr(message, "components", None)),
    )


def build_discord_client(settings: DiscordParentAgentSettings | None = None):
    """Create, but do not start, a client that exposes only private text DMs."""
    try:
        import discord
    except ImportError as exc:  # pragma: no cover - operational dependency guard
        raise RuntimeError("discord.py must be installed to run the Discord transport") from exc

    configured = settings or DiscordParentAgentSettings()
    if not configured.transport_configured:
        raise RuntimeError("Discord transport is disabled or missing its dedicated credentials")

    intents = discord.Intents.none()
    intents.messages = True
    intents.message_content = True
    client = discord.Client(intents=intents)
    gateway = DiscordMultiAgentGateway(configured)

    @client.event
    async def on_message(message) -> None:
        if message.author.bot:
            return
        inbound = normalize_discord_message(message)
        outbound = await gateway.handle(inbound)
        if outbound is not None:
            await message.reply(outbound.content, mention_author=False)

    return client


def run_discord_transport() -> None:
    settings = DiscordParentAgentSettings()
    client = build_discord_client(settings)
    logger.info("Starting Discord Freyja 6.2 DM transport")
    client.run(settings.discord_bot_token, log_handler=None)
