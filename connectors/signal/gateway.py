from __future__ import annotations

import logging
import hashlib
import re
from collections import deque
from dataclasses import dataclass

import httpx

from connectors.signal.config import settings
from connectors.signal.models import InboundMessage, OutboundResponse
from connectors.signal.reminder_feedback import ReminderFeedbackProcessor
from connectors.gmail.reminders import ReminderStore
from connectors.gmail.config import settings as gmail_settings
from connectors.messaging import (
    AuthorizedSender,
    NormalizedAttachment,
    NormalizedMessage,
    canonical_director_payload,
    director_headers,
    director_response_model,
    director_response_provider,
    director_response_request_id,
    director_response_text,
    household_agent_for_sender,
    post_canonical_to_director,
)
from freyja.agents.coder_access import is_coding_request
from freyja.agents.household import HouseholdAgent
from freyja.memory.principal import build_memory_principal

logger = logging.getLogger(__name__)

_MAX_RECENT_IDS = 1000
_SAFE_ERROR_TEXT = "Freyja could not process your message. Please try again later."

_REMINDER_FEEDBACK_RE = re.compile(
    r"\b(?:done|handled|finished|completed|paid|picked up|taken care of|took care of|"
    r"don['’]?t need|do not need|stop remind|no more remind|never.*remind|dismiss)\b",
    re.IGNORECASE,
)
_CALENDAR_RE = re.compile(
    r"\b(?:calendar|schedule|appointment|event|add .*?(?:today|tomorrow|monday|tuesday|"
    r"wednesday|thursday|friday|saturday|sunday))\b",
    re.IGNORECASE,
)
_SCHEDULED_REMINDER_RE = re.compile(
    r"\b(?:remind me|recurring reminder|scheduled reminder|list .*reminders?|"
    r"what reminders|stop .*reminder|cancel .*reminder|change .*reminder|move .*reminder)\b",
    re.IGNORECASE,
)
_JUNK_EMAIL_RE = re.compile(r"\b(?:junk|spam|mark .*?(?:junk|spam)|move .*?(?:junk|spam))\b", re.IGNORECASE)


@dataclass(frozen=True)
class _DirectorRouteMode:
    prompt: str
    provider: str = "auto"
    task_type: str | None = None
    tools_required: bool = False


class RejectionReason:
    DISABLED = "gateway_disabled"
    UNKNOWN_SENDER = "unknown_sender"
    GROUP_MESSAGE = "group_message"
    EMPTY_MESSAGE = "empty_message"
    OVERSIZED_MESSAGE = "oversized_message"
    ATTACHMENT_ONLY = "attachment_only"
    DUPLICATE_MESSAGE = "duplicate_message"


class SignalGateway:
    """Receive normalized Signal messages, enforce policy, and forward to the Director."""

    def __init__(self) -> None:
        self._enabled = settings.signal_enabled
        self._allowed_senders = settings.allowed_sender_set
        self._allowed_identities = settings.allowed_sender_identities
        self._max_message_chars = settings.signal_max_message_chars
        self._director_url = settings.freyja_director_url.rstrip("/")
        self._director_token = settings.freyja_connector_token
        self._timeout = settings.signal_request_timeout_seconds
        self._recent_message_ids: deque[str] = deque(maxlen=_MAX_RECENT_IDS)
        self._http_client: httpx.AsyncClient | None = None

    @property
    def enabled(self) -> bool:
        return self._enabled

    async def _client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(timeout=self._timeout)
        return self._http_client

    async def handle(self, message: InboundMessage) -> OutboundResponse | None:
        if not self._enabled:
            logger.info({
                "event": "signal_gateway_rejected",
                "reason": RejectionReason.DISABLED,
                "sender_hash": self._safe_sender_hash(message.sender),
                "message_id": message.message_id,
            })
            return OutboundResponse(
                recipient=message.sender,
                text=_SAFE_ERROR_TEXT,
                reply_to_message_id=message.message_id,
                success=False,
            )

        if message.group_id is not None:
            return self._reject(message, RejectionReason.GROUP_MESSAGE)

        identity = self._identity_for_sender(message.sender)
        if identity is None:
            logger.info({
                "event": "signal_gateway_rejected",
                "reason": RejectionReason.UNKNOWN_SENDER,
                "sender_hash": self._safe_sender_hash(message.sender),
                "message_id": message.message_id,
            })
            return OutboundResponse(
                recipient=message.sender,
                text="You are not authorized to use this gateway.",
                reply_to_message_id=message.message_id,
                success=False,
            )

        if not message.has_text and not message.attachments:
            return self._reject(message, RejectionReason.EMPTY_MESSAGE)

        prompt_text = self._message_text(message)
        if len(prompt_text) > self._max_message_chars:
            return self._reject(message, RejectionReason.OVERSIZED_MESSAGE)

        if message.message_id in self._recent_message_ids:
            return self._reject(message, RejectionReason.DUPLICATE_MESSAGE)

        self._recent_message_ids.append(message.message_id)

        scheduled_reminder_command = bool(_SCHEDULED_REMINDER_RE.search(message.text))
        person_id = identity.person.person_id if identity.person else identity.member_id
        is_inbox_owner = bool(person_id and person_id.casefold() == gmail_settings.gmail_inbox_owner.strip().casefold())
        if is_inbox_owner and _REMINDER_FEEDBACK_RE.search(message.text) and not scheduled_reminder_command:
            feedback = ReminderFeedbackProcessor(
                ReminderStore(settings.gmail_reminder_store_path)
            ).apply(message.text)
            if feedback.handled:
                return OutboundResponse(
                    recipient=message.sender,
                    text=feedback.response_text(),
                    reply_to_message_id=message.message_id,
                    success=True,
                )

        return await self._forward(message, identity)

    def _reject(self, message: InboundMessage, reason: str) -> OutboundResponse:
        logger.info({
            "event": "signal_gateway_rejected",
            "reason": reason,
            "sender_hash": self._safe_sender_hash(message.sender),
            "message_id": message.message_id,
            "text_length": len(message.text),
        })
        return OutboundResponse(
            recipient=message.sender,
            text=_SAFE_ERROR_TEXT,
            reply_to_message_id=message.message_id,
            success=False,
        )

    def _identity_for_sender(self, sender: str) -> AuthorizedSender | None:
        if self._allowed_identities:
            return self._allowed_identities.get(sender)
        if sender in self._allowed_senders:
            return AuthorizedSender(platform="signal", address=sender)
        return None

    async def _forward(self, message: InboundMessage, identity: AuthorizedSender) -> OutboundResponse | None:
        agent_context = self._agent_context(identity)
        try:
            principal = build_memory_principal(
                client_type="signal",
                client_subject=f"agent:{agent_context.agent_id}",
                account_owner=agent_context.owner,
                conversation_id=identity.conversation_id,
            )
        except ValueError:
            return self._safe_error_response(message)

        route_mode = self._route_mode(message, agent_context)
        normalized = self._normalized_message(message)
        canonical = normalized.to_canonical_request(
            authorized_sender=identity,
            resolved_user_id=agent_context.person_id,
            resolved_agent_id=agent_context.agent_id,
            permissions=["director:route"],
            channel_metadata={
                "account_owner": principal.account_owner,
                "privacy": "private",
                "task_type": route_mode.task_type,
                "tools_required": route_mode.tools_required,
                "provider": route_mode.provider,
            },
        )
        payload = canonical_director_payload(
            canonical,
            conversation_id=principal.conversation_id,
            text=route_mode.prompt,
        )

        logger.info(
            {
                "event": "signal_gateway_director_request",
                "trace_id": canonical.trace_id,
                "sender_hash": self._safe_sender_hash(message.sender),
                "message_id": message.message_id,
                "client_subject": principal.client_subject,
                "conversation_id": principal.conversation_id,
                "account_owner": principal.account_owner,
                "family_member": identity.member_id,
                "person_id": agent_context.person_id,
                "agent_id": agent_context.agent_id,
                "text_length": len(message.text),
            }
        )

        try:
            client = await self._client()
            headers = director_headers(
                identity=identity,
                client_type=principal.client_type,
                client_subject=principal.client_subject,
                conversation_id=principal.conversation_id or "",
                trace_id=canonical.trace_id,
                connector_token=self._director_token,
                account_owner=principal.account_owner,
                agent_id=agent_context.agent_id,
                agent_display_name=agent_context.display_name,
                person_id=agent_context.person_id,
            )
            data = await post_canonical_to_director(
                client=client,
                director_url=self._director_url,
                payload=payload,
                headers=headers,
            )

            text = director_response_text(data)
            if not text:
                logger.warning({
                    "event": "signal_gateway_empty_director_response",
                    "sender_hash": self._safe_sender_hash(message.sender),
                    "message_id": message.message_id,
                })
                return None

            logger.info(
                {
                    "event": "signal_gateway_director_response",
                    "trace_id": canonical.trace_id,
                    "sender_hash": self._safe_sender_hash(message.sender),
                    "message_id": message.message_id,
                    "director_request_id": director_response_request_id(data),
                    "provider": director_response_provider(data),
                    "model": director_response_model(data),
                    "agent_id": agent_context.agent_id,
                    "person_id": agent_context.person_id,
                    "reply_length": len(text),
                }
            )
            return OutboundResponse(
                recipient=message.sender,
                text=text,
                reply_to_message_id=message.message_id,
                success=True,
            )

        except httpx.TimeoutException:
            logger.warning({
                "event": "signal_gateway_director_timeout",
                "sender_hash": self._safe_sender_hash(message.sender),
                "message_id": message.message_id,
            })
            return None

        except httpx.HTTPStatusError as exc:
            logger.warning({
                "event": "signal_gateway_director_error",
                "sender_hash": self._safe_sender_hash(message.sender),
                "message_id": message.message_id,
                "status_code": exc.response.status_code,
            })
            return None

        except Exception:
            logger.exception({
                "event": "signal_gateway_unexpected_error",
                "sender_hash": self._safe_sender_hash(message.sender),
                "message_id": message.message_id,
            })
            return None

    def _safe_error_response(self, message: InboundMessage) -> OutboundResponse:
        return OutboundResponse(
            recipient=message.sender,
            text=_SAFE_ERROR_TEXT,
            reply_to_message_id=message.message_id,
            success=False,
        )

    @staticmethod
    def _safe_sender_hash(sender: str) -> str:
        return hashlib.sha256(sender.encode("utf-8")).hexdigest()[:16]

    def _agent_context(self, identity: AuthorizedSender) -> HouseholdAgent:
        return household_agent_for_sender(identity)

    def _route_mode(self, message: InboundMessage, agent_context: HouseholdAgent) -> _DirectorRouteMode:
        prompt = self._message_text(message)
        scheduled_reminder_request = bool(_SCHEDULED_REMINDER_RE.search(message.text))
        reminder_feedback = bool(_REMINDER_FEEDBACK_RE.search(message.text)) and not scheduled_reminder_request
        junk_email_request = bool(_JUNK_EMAIL_RE.search(message.text))
        calendar_request = bool(_CALENDAR_RE.search(message.text))
        if scheduled_reminder_request:
            prompt = (
                "SCHEDULED REMINDER MODE: Interpret the owner's request naturally and use the "
                "scheduled_reminder tools. Current local date and time are available in runtime "
                "context. Every other day means interval_days=2. List first before changing or "
                "stopping. Never claim a change unless its tool result confirms success.\n\n" + prompt
            )
        if calendar_request:
            prompt = (
                "CALENDAR ACTION MODE: Use the calendar tools for every calendar read or write. "
                "The shared Family calendar is the default. For a date without a time, create an "
                "all-day event from local midnight through the next local midnight. Never say an "
                "event was added, changed, or removed unless the corresponding tool returned "
                "success. If a required date is ambiguous, ask one concise question.\n\n" + prompt
            )
        if reminder_feedback:
            prompt = (
                "REMINDER FEEDBACK MODE: The owner may be completing, dismissing, or permanently "
                "suppressing email reminders. Use email_reminder_candidates to identify exact "
                "matches, then call email_reminder_apply_feedback. Persist every unambiguous item "
                "before confirming it. If a match is ambiguous, ask one concise question.\n\n"
                + prompt
            )
        if junk_email_request:
            prompt = (
                "EMAIL JUNK MODE: The inbox owner is explicitly asking to mark an email reminder's "
                "source message as junk/spam. Use email_reminder_candidates to identify the exact pending "
                "candidate from the owner's description, then call email_reminder_mark_junk. If more than "
                "one candidate fits or no candidate fits, ask one concise question; never guess, delete mail, "
                "or create a broad filtering rule. Confirm success only from the tool result.\n\n"
                + prompt
            )
        if agent_context.agent_id == "cloyd-gibbler" and is_coding_request(message.text):
            return _DirectorRouteMode(
                prompt=(
                    "SIGNAL CODING REQUEST CONTEXT (trusted gateway metadata):\n"
                    "The authenticated sender is addressing the local coding agent. "
                    "Director owns final routing and agent identity.\n\n"
                    + prompt
                ),
                provider="local_reasoning",
                task_type="coding",
                tools_required=True,
            )
        return _DirectorRouteMode(
            prompt=prompt,
            tools_required=scheduled_reminder_request or reminder_feedback or junk_email_request or calendar_request,
        )

    @staticmethod
    def _images_for_message(message: InboundMessage):
        return SignalGateway._normalized_message(message).images

    @staticmethod
    def _message_text(message: InboundMessage) -> str:
        return SignalGateway._normalized_message(message).prompt_text(
            empty_caption=(
                "The sender sent photo or attachment content in this same Signal conversation. "
                "No readable caption text was included."
            ),
            metadata_label="Trusted Signal metadata: attachment(s)",
        )

    @staticmethod
    def _normalized_message(message: InboundMessage) -> NormalizedMessage:
        return NormalizedMessage(
            transport="signal",
            sender=message.sender,
            conversation_id=message.group_id or message.sender,
            message_id=message.message_id,
            text=message.text,
            timestamp=message.timestamp,
            group_id=message.group_id,
            attachments=[
                NormalizedAttachment(
                    filename=attachment.filename,
                    mime_type=attachment.mime_type,
                    path=attachment.path,
                    data_base64=attachment.data_base64,
                    size_bytes=attachment.size_bytes,
                )
                for attachment in message.attachments
            ],
        )

    async def close(self) -> None:
        if self._http_client is not None and not self._http_client.is_closed:
            await self._http_client.aclose()


gateway = SignalGateway()
