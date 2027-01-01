from __future__ import annotations

import logging
import hashlib
from collections import deque
from datetime import datetime, timezone
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from connectors.signal.config import SignalSettings
from connectors.signal.models import InboundMessage, OutboundResponse, SignalAttachment

logger = logging.getLogger(__name__)


class SignalMessageHandler(Protocol):
    async def handle(self, message: InboundMessage) -> OutboundResponse: ...


class SignalTransportError(RuntimeError):
    """A recoverable signal-cli REST transport failure."""


class UnsupportedSignalEvent(ValueError):
    """Signal traffic that is not a supported inbound data message."""


class SignalRestTransport:
    """HTTP adapter for bbernhard/signal-cli-rest-api.

    The adapter owns wire-format parsing and delivery. SignalGateway remains
    responsible for authorization, duplicate suppression, and message policy.
    """

    def __init__(
        self,
        gateway: SignalMessageHandler,
        settings: SignalSettings | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._gateway = gateway
        self._settings = settings or SignalSettings()
        self._base_url = self._settings.signal_rest_api_url.rstrip("/")
        self._account_number = self._settings.signal_account_number.strip()
        self._http_client = http_client
        self._owns_http_client = http_client is None
        self._sent_timestamps: deque[int] = deque(maxlen=1000)

    async def _client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(
                timeout=self._settings.signal_transport_timeout_seconds
            )
            self._owns_http_client = True
        return self._http_client

    @staticmethod
    def parse_event(event: Any) -> InboundMessage:
        """Normalize a receive response event or JSON-RPC receive notification."""
        if not isinstance(event, dict):
            raise UnsupportedSignalEvent("event is not an object")

        payload = event
        params = payload.get("params")
        if isinstance(params, dict):
            payload = params
            result = payload.get("result")
            if isinstance(result, dict):
                payload = result

        envelope = payload.get("envelope")
        if not isinstance(envelope, dict):
            raise UnsupportedSignalEvent("event has no envelope")

        data_message = envelope.get("dataMessage")
        is_sync_message = False
        if not isinstance(data_message, dict):
            sync_message = envelope.get("syncMessage")
            sent_message = sync_message.get("sentMessage") if isinstance(sync_message, dict) else None
            if isinstance(sent_message, dict):
                data_message = sent_message
                is_sync_message = True
        if not isinstance(data_message, dict):
            raise UnsupportedSignalEvent("event is not a data message")

        sender = envelope.get("sourceNumber") or envelope.get("source") or payload.get("account")
        timestamp_ms = data_message.get("timestamp") or envelope.get("timestamp")
        if not isinstance(sender, str) or not sender.strip():
            raise UnsupportedSignalEvent("data message has no sender")
        if is_sync_message:
            destination = data_message.get("destinationNumber") or data_message.get("destination")
            if destination != sender:
                raise UnsupportedSignalEvent("sync message is not a note to self")
        if not isinstance(timestamp_ms, int):
            raise UnsupportedSignalEvent("data message has no timestamp")

        text = data_message.get("message")
        if not isinstance(text, str):
            text = ""
        attachments = SignalRestTransport._parse_attachments(data_message)

        group_id: str | None = None
        group_info = data_message.get("groupInfo")
        if isinstance(group_info, dict):
            raw_group_id = group_info.get("groupId")
            if isinstance(raw_group_id, str) and raw_group_id:
                group_id = raw_group_id

        try:
            timestamp = datetime.fromtimestamp(timestamp_ms / 1000, tz=timezone.utc)
        except (OverflowError, OSError, ValueError) as exc:
            raise UnsupportedSignalEvent("data message has an invalid timestamp") from exc

        return InboundMessage(
            sender=sender,
            text=text,
            message_id=f"{_safe_identifier(sender)}:{timestamp_ms}",
            timestamp=timestamp,
            group_id=group_id,
            is_sync_message=is_sync_message,
            attachments=attachments,
        )

    def _consume_sent_timestamp(self, timestamp_ms: int) -> bool:
        try:
            self._sent_timestamps.remove(timestamp_ms)
        except ValueError:
            return False
        return True

    @staticmethod
    def _parse_attachments(data_message: dict[str, Any]) -> list[SignalAttachment]:
        raw_attachments = data_message.get("attachments")
        if not isinstance(raw_attachments, list):
            return []
        attachments: list[SignalAttachment] = []
        for item in raw_attachments:
            if not isinstance(item, dict):
                continue
            filename = _first_string(item, "filename", "fileName", "name")
            path = _first_string(item, "path", "localPath", "storedFilename")
            mime_type = _first_string(item, "contentType", "mime_type", "mimeType")
            data_base64 = _first_string(item, "data", "data_base64", "base64")
            size = item.get("size") or item.get("size_bytes")
            attachments.append(
                SignalAttachment(
                    filename=filename,
                    mime_type=mime_type,
                    path=path,
                    data_base64=data_base64,
                    size_bytes=size if isinstance(size, int) and size >= 0 else None,
                )
            )
        return attachments

    async def poll_once(self) -> list[OutboundResponse]:
        """Fetch available events, forward supported messages, and send replies."""
        if not self._account_number:
            raise SignalTransportError("SIGNAL_ACCOUNT_NUMBER is not configured")

        account = quote(self._account_number, safe="")
        try:
            client = await self._client()
            response = await client.get(f"{self._base_url}/v1/receive/{account}")
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning(
                {
                    "event": "signal_transport_receive_failed",
                    "error_type": type(exc).__name__,
                }
            )
            raise SignalTransportError("Signal receive failed") from exc

        if payload is None:
            events: list[Any] = []
        elif isinstance(payload, list):
            events = payload
        elif isinstance(payload, dict) and "envelope" in payload:
            events = [payload]
        else:
            raise SignalTransportError("Signal receive returned an unexpected payload")

        replies: list[OutboundResponse] = []
        for event in events:
            try:
                message = self.parse_event(event)
            except UnsupportedSignalEvent as exc:
                logger.info(
                    {
                        "event": "signal_transport_event_rejected",
                        "reason": str(exc),
                    }
                )
                continue

            timestamp_ms = int(message.timestamp.timestamp() * 1000) if message.timestamp else 0
            if message.is_sync_message and self._consume_sent_timestamp(timestamp_ms):
                logger.info({
                    "event": "signal_transport_event_rejected",
                    "reason": "outbound_echo",
                })
                continue

            if message.sender == self._account_number and not message.is_sync_message:
                logger.info(
                    {
                        "event": "signal_transport_event_rejected",
                        "reason": "self_message",
                    }
                )
                continue

            reply = await self._gateway.handle(message)
            if reply is None:
                logger.warning(
                    {
                        "event": "signal_transport_no_reply",
                        "message_id": message.message_id,
                    }
                )
                continue
            await self.send(reply)
            replies.append(reply)
            logger.info(
                {
                    "event": "signal_transport_reply_sent",
                    "recipient_hash": _safe_identifier(reply.recipient),
                    "message_id": reply.reply_to_message_id,
                    "success": reply.success,
                    "reply_length": len(reply.text),
                }
            )

        return replies

    async def send(self, response: OutboundResponse) -> None:
        """Deliver a normalized gateway response through the REST wrapper."""
        if not self._account_number:
            raise SignalTransportError("SIGNAL_ACCOUNT_NUMBER is not configured")

        payload = {
            "message": response.text,
            "number": self._account_number,
            "recipients": [response.recipient],
        }
        try:
            client = await self._client()
            result = await client.post(f"{self._base_url}/v2/send", json=payload)
            result.raise_for_status()
            try:
                response_payload = result.json()
            except ValueError:
                response_payload = {}
            timestamp = response_payload.get("timestamp") if isinstance(response_payload, dict) else None
            if isinstance(timestamp, str) and timestamp.isdigit():
                timestamp = int(timestamp)
            if isinstance(timestamp, int):
                self._sent_timestamps.append(timestamp)
        except httpx.HTTPError as exc:
            logger.warning(
                {
                    "event": "signal_transport_send_failed",
                    "recipient_hash": _safe_identifier(response.recipient),
                    "error_type": type(exc).__name__,
                }
            )
            raise SignalTransportError("Signal send failed") from exc

    async def close(self) -> None:
        if (
            self._owns_http_client
            and self._http_client is not None
            and not self._http_client.is_closed
        ):
            await self._http_client.aclose()


def _safe_identifier(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def _first_string(payload: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None
