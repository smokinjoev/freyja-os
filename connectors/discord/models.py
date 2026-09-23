"""Normalized Discord messages used before any parent-agent delegation."""

from __future__ import annotations

from pydantic import BaseModel, Field


class DiscordInboundMessage(BaseModel):
    message_id: str = Field(min_length=1, max_length=128)
    channel_id: str = Field(min_length=1, max_length=128)
    author_id: int
    content: str = ""
    is_direct_message: bool = False
    has_attachments: bool = False
    has_embeds: bool = False
    has_components: bool = False


class DiscordOutboundMessage(BaseModel):
    channel_id: str
    reply_to_message_id: str
    content: str
    success: bool = True
