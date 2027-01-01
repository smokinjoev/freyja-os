from __future__ import annotations

import logging
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from connectors.signal.config import SignalSettings
from connectors.signal.gateway import RejectionReason, SignalGateway
from connectors.signal.models import InboundMessage, SignalAttachment
from connectors.messaging import parse_allowed_senders
from tests.test_media import SIMPLE_PDF_BASE64


def _make_request() -> httpx.Request:
    return httpx.Request("POST", "http://127.0.0.1:8000/route")


def _ok_response(data: dict) -> httpx.Response:
    return httpx.Response(200, json=data, request=_make_request())


def _error_response(status: int, payload: dict | None = None, text: str = "") -> httpx.Response:
    body = payload or {}
    return httpx.Response(status, json=body, request=_make_request(), text=text)


@pytest.fixture
async def enabled_gateway(tmp_path, monkeypatch):
    monkeypatch.setenv("SIGNAL_ENABLED", "true")
    monkeypatch.setenv("SIGNAL_ALLOWED_SENDERS", "+15551234567")
    monkeypatch.setenv("SIGNAL_MAX_MESSAGE_CHARS", "4000")
    monkeypatch.setenv("FREYJA_DIRECTOR_URL", "http://127.0.0.1:8000")
    monkeypatch.setenv("SIGNAL_REQUEST_TIMEOUT_SECONDS", "5")

    gw = SignalGateway()
    gw._enabled = True
    gw._allowed_senders = {"+15551234567"}
    gw._max_message_chars = 4000
    gw._director_url = "http://127.0.0.1:8000"
    gw._timeout = 5.0
    yield gw
    if gw._http_client is not None and not gw._http_client.is_closed:
        await gw._http_client.aclose()


def make_message(sender: str, text: str, message_id: str, group_id: str | None = None) -> InboundMessage:
    return InboundMessage(
        sender=sender,
        text=text,
        message_id=message_id,
        group_id=group_id,
    )


def make_photo_message(sender: str, message_id: str) -> InboundMessage:
    return InboundMessage(
        sender=sender,
        text="",
        message_id=message_id,
        attachments=[
            SignalAttachment(
                filename="photo.png",
                mime_type="image/png",
                data_base64="ZmFrZQ==",
            )
        ],
    )


@pytest.mark.asyncio
async def test_approved_sender_is_forwarded(enabled_gateway):
    message = make_message("+15551234567", "Hello Freyja", "msg-001")

    mock_response = _ok_response({
        "provider": "local_reasoning",
        "model": "gpt-oss-freyja:20b-analysis-prefill",
        "response": "Local auto hello",
        "reason": "auto default routed to Vulcan/local_reasoning",
        "request_id": "req-001",
    })

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_response
        result = await enabled_gateway.handle(message)

    assert result.success is True
    assert result.recipient == "+15551234567"
    assert result.text == "Local auto hello"
    assert result.reply_to_message_id == "msg-001"
    mock_post.assert_awaited_once()
    _, kwargs = mock_post.call_args
    assert mock_post.await_args.args[0].endswith("/canonical/route")
    assert kwargs["json"]["text"] == "Hello Freyja"
    assert kwargs["json"]["channel_metadata"]["provider"] == "auto"
    assert kwargs["json"]["channel_metadata"]["privacy"] == "private"
    assert kwargs["json"]["channel_metadata"]["tools_required"] is False
    assert kwargs["json"]["conversation_id"].startswith("signal-conv:")
    assert kwargs["json"]["trace_id"]
    assert "images" not in kwargs["json"]
    headers = kwargs["headers"]
    assert headers["X-Freyja-Client-Type"] == "signal"
    assert headers["X-Freyja-Client-Subject"] == "agent:freyja"
    assert headers["X-Freyja-Account-Owner"] == "person:family"
    assert headers["X-Freyja-Agent-Id"] == "freyja"
    assert headers["X-Freyja-Conversation-Id"] == kwargs["json"]["conversation_id"]
    assert headers["X-Freyja-Trace-Id"] == kwargs["json"]["trace_id"]
    assert "+15551234567" not in str(headers)


@pytest.mark.asyncio
async def test_director_token_is_sent_as_bearer_header(enabled_gateway):
    enabled_gateway._director_token = "test-connector-token"
    message = make_message("+15551234567", "Hello Freyja", "msg-auth")

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = _ok_response({"response": "Authenticated hello"})
        result = await enabled_gateway.handle(message)

    assert result.success is True
    headers = mock_post.await_args.kwargs["headers"]
    assert headers["Authorization"] == "Bearer test-connector-token"
    assert headers["X-Freyja-Client-Type"] == "signal"
    assert mock_post.await_args.kwargs["json"]["channel_metadata"]["privacy"] == "private"


@pytest.mark.asyncio
async def test_photo_only_signal_message_forwards_image(enabled_gateway):
    message = make_photo_message("+15551234567", "signal-photo")

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = _ok_response({"response": "That is a photo."})
        result = await enabled_gateway.handle(message)

    assert result.success is True
    payload = mock_post.await_args.kwargs["json"]
    assert "photo or attachment content" in payload["text"]
    assert payload["attachments"][0]["media_type"] == "image/png"
    assert payload["attachments"][0]["data_base64"] == "ZmFrZQ=="
    assert payload["attachments"][0]["filename"] == "photo.png"


@pytest.mark.asyncio
async def test_signal_missing_image_payload_is_not_sent_as_inspected_image(enabled_gateway):
    message = InboundMessage(
        sender="+15551234567",
        text="What is in this?",
        message_id="signal-missing-photo",
        attachments=[
            SignalAttachment(
                filename="photo.png",
                mime_type="image/png",
                size_bytes=1234,
            )
        ],
    )

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = _ok_response({"response": "I cannot inspect the image."})
        result = await enabled_gateway.handle(message)

    assert result.success is True
    payload = mock_post.await_args.kwargs["json"]
    assert payload["attachments"][0]["data_base64"] is None
    assert "image payload unavailable" in payload["text"]
    assert "Do not describe their contents" in payload["text"]


@pytest.mark.asyncio
async def test_signal_pdf_payload_adds_extracted_document_text(enabled_gateway):
    message = InboundMessage(
        sender="+15551234567",
        text="What does this say?",
        message_id="signal-pdf",
        attachments=[
            SignalAttachment(
                filename="plan.pdf",
                mime_type="application/pdf",
                data_base64=SIMPLE_PDF_BASE64,
            )
        ],
    )

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = _ok_response({"response": "It mentions dinner Friday."})
        result = await enabled_gateway.handle(message)

    assert result.success is True
    payload = mock_post.await_args.kwargs["json"]
    assert "Extracted PDF/document text" in payload["text"]
    assert "Family dinner Friday" in payload["text"]


@pytest.mark.asyncio
async def test_signal_identity_mapping_happens_after_allowlist_validation(enabled_gateway):
    message = make_message("+19998887777", "Hello Freyja", "msg-unauthorized")

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        result = await enabled_gateway.handle(message)

    assert result.success is False
    mock_post.assert_not_called()


@pytest.mark.asyncio
async def test_blocked_sender_receives_rejection():
    gw = SignalGateway()
    gw._enabled = True
    gw._allowed_senders = {"+15551234567"}

    message = make_message("+19998887777", "Hello Freyja", "msg-002")
    result = await gw.handle(message)

    assert result.success is False
    assert "not authorized" in result.text.lower()


@pytest.mark.asyncio
async def test_rejection_logs_hash_sender_not_phone_number(caplog):
    gw = SignalGateway()
    gw._enabled = True
    gw._allowed_senders = {"+15551234567"}

    caplog.set_level(logging.INFO, logger="connectors.signal.gateway")
    result = await gw.handle(make_message("+19998887777", "Hello Freyja", "msg-log"))

    assert result.success is False
    assert "+19998887777" not in caplog.text
    assert "sender_hash" in caplog.text


@pytest.mark.asyncio
async def test_signal_director_trace_logs_agent_without_phone_number(enabled_gateway, caplog):
    enabled_gateway._allowed_identities = parse_allowed_senders("joe=+15551234567", "signal")
    enabled_gateway._allowed_senders = set(enabled_gateway._allowed_identities)
    caplog.set_level(logging.INFO, logger="connectors.signal.gateway")

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = _ok_response(
            {
                "provider": "ollama",
                "model": "qwen2.5:7b",
                "response": "Hi Joe",
                "request_id": "req-signal",
            }
        )
        result = await enabled_gateway.handle(make_message("+15551234567", "Hello", "msg-trace"))

    assert result.success is True
    assert "signal_gateway_director_request" in caplog.text
    assert "signal_gateway_director_response" in caplog.text
    assert "cloyd-gibbler" in caplog.text
    assert "req-signal" in caplog.text
    assert "+15551234567" not in caplog.text


@pytest.mark.asyncio
async def test_disabled_gateway_rejects_all():
    gw = SignalGateway()
    gw._enabled = False

    message = make_message("+15551234567", "Hello Freyja", "msg-003")
    result = await gw.handle(message)

    assert result.success is False
    assert result.text == "Freyja could not process your message. Please try again later."


@pytest.mark.asyncio
async def test_empty_message_is_rejected(enabled_gateway):
    message = make_message("+15551234567", "   ", "msg-004")
    result = await enabled_gateway.handle(message)

    assert result.success is False
    assert result.text == "Freyja could not process your message. Please try again later."


@pytest.mark.asyncio
async def test_oversized_message_is_rejected(enabled_gateway):
    long_text = "x" * 4001
    message = make_message("+15551234567", long_text, "msg-005")
    result = await enabled_gateway.handle(message)

    assert result.success is False
    assert result.text == "Freyja could not process your message. Please try again later."


@pytest.mark.asyncio
async def test_attachment_only_message_is_rejected(enabled_gateway):
    message = make_message("+15551234567", "", "msg-006")
    result = await enabled_gateway.handle(message)

    assert result.success is False
    assert result.text == "Freyja could not process your message. Please try again later."


@pytest.mark.asyncio
async def test_duplicate_message_is_rejected(enabled_gateway):
    message = make_message("+15551234567", "Hello again", "msg-007")

    mock_response = _ok_response({"response": "Hi"})

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_response
        first = await enabled_gateway.handle(message)
        second = await enabled_gateway.handle(message)

    assert first.success is True
    assert second.success is False
    assert mock_post.await_count == 1


@pytest.mark.asyncio
async def test_director_success_returns_response(enabled_gateway):
    message = make_message("+15551234567", "What is the weather?", "msg-008")
    mock_response = _ok_response({"response": "It is sunny."})

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_response
        result = await enabled_gateway.handle(message)

    assert result.success is True
    assert result.text == "It is sunny."


@pytest.mark.asyncio
async def test_director_timeout_returns_no_gateway_authored_reply(enabled_gateway):
    message = make_message("+15551234567", "Slow question", "msg-009")

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.side_effect = httpx.TimeoutException("Request timed out")
        result = await enabled_gateway.handle(message)

    assert result is None


@pytest.mark.asyncio
async def test_director_503_returns_no_gateway_authored_reply(enabled_gateway):
    message = make_message("+15551234567", "Broken question", "msg-010")

    error_response = _error_response(503, text="Service Unavailable")
    error_response.raise_for_status = lambda: (_ for _ in ()).throw(
        httpx.HTTPStatusError(
            "Service Unavailable",
            request=_make_request(),
            response=error_response,
        )
    )

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = error_response
        result = await enabled_gateway.handle(message)

    assert result is None


@pytest.mark.asyncio
async def test_director_error_details_are_not_sent_to_signal(enabled_gateway):
    message = make_message("+15551234567", "Error question", "msg-011")

    error_response = _error_response(503, payload={"detail": "Authorization: Bearer sk-secret-12345"})
    error_response.raise_for_status = lambda: (_ for _ in ()).throw(
        httpx.HTTPStatusError(
            "Service Unavailable",
            request=_make_request(),
            response=error_response,
        )
    )

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = error_response
        result = await enabled_gateway.handle(message)

    assert result is None


@pytest.mark.asyncio
async def test_provider_defaults_to_auto(enabled_gateway):
    message = make_message("+15551234567", "Route me", "msg-012")

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = _ok_response({"response": "OK"})
        await enabled_gateway.handle(message)

    _, kwargs = mock_post.call_args
    assert kwargs["json"]["channel_metadata"]["provider"] == "auto"


@pytest.mark.asyncio
async def test_group_message_is_rejected(enabled_gateway):
    message = make_message("+15551234567", "Hello group", "msg-013", group_id="group-001")
    result = await enabled_gateway.handle(message)

    assert result.success is False
    assert result.text == "Freyja could not process your message. Please try again later."


def test_settings_allowed_sender_set():
    s = SignalSettings(signal_allowed_senders="+111,+222 , +333")
    assert s.allowed_sender_set == {"+111", "+222", "+333"}


def test_settings_allowed_sender_set_supports_family_aliases():
    s = SignalSettings(signal_allowed_senders="joe=+111,beth=+222")
    assert s.allowed_sender_set == {"+111", "+222"}
    assert s.allowed_sender_identities["+111"].member_id == "joe"


def test_settings_allowed_sender_set_empty():
    s = SignalSettings()
    assert s.allowed_sender_set == set()


@pytest.mark.asyncio
async def test_joe_alias_routes_to_cloyd_gibbler_private_agent(enabled_gateway):
    enabled_gateway._allowed_identities = parse_allowed_senders("joe=+15551234567,beth=+15557654321", "signal")
    enabled_gateway._allowed_senders = set(enabled_gateway._allowed_identities)
    message = make_message("+15551234567", "Hello from Joe", "msg-family")

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = _ok_response({"response": "Hi Joe"})
        result = await enabled_gateway.handle(message)

    assert result.success is True
    payload = mock_post.await_args.kwargs["json"]
    headers = mock_post.await_args.kwargs["headers"]
    assert payload["text"] == "Hello from Joe"
    assert payload["channel_metadata"]["privacy"] == "private"
    assert payload["channel_metadata"]["tools_required"] is False
    assert headers["X-Freyja-Family-Member"] == "joe"
    assert headers["X-Freyja-Client-Subject"] == "agent:cloyd-gibbler"
    assert headers["X-Freyja-Account-Owner"] == "person:joe"
    assert headers["X-Freyja-Agent-Id"] == "cloyd-gibbler"
    assert headers["X-Freyja-Person-Id"] == "joe"
    assert "+15551234567" not in str(headers)


@pytest.mark.asyncio
async def test_beth_alias_routes_to_benedict_private_agent(enabled_gateway):
    enabled_gateway._allowed_identities = parse_allowed_senders("joe=+15551234567,beth=+15557654321", "signal")
    enabled_gateway._allowed_senders = set(enabled_gateway._allowed_identities)
    message = make_message("+15557654321", "Hello from Beth", "msg-beth")

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = _ok_response({"response": "Hi Beth"})
        result = await enabled_gateway.handle(message)

    assert result.success is True
    payload = mock_post.await_args.kwargs["json"]
    headers = mock_post.await_args.kwargs["headers"]
    assert payload["text"] == "Hello from Beth"
    assert payload["channel_metadata"]["privacy"] == "private"
    assert payload["channel_metadata"]["tools_required"] is False
    assert headers["X-Freyja-Client-Subject"] == "agent:benedict"
    assert headers["X-Freyja-Account-Owner"] == "person:beth"
    assert headers["X-Freyja-Agent-Id"] == "benedict"


@pytest.mark.asyncio
async def test_benedict_signal_path_matches_cloyd_simple_chat_path(enabled_gateway):
    enabled_gateway._allowed_identities = parse_allowed_senders("joe=+15551234567,beth=+15557654321", "signal")
    enabled_gateway._allowed_senders = set(enabled_gateway._allowed_identities)

    async def route(sender: str, text: str, message_id: str):
        with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
            mock_post.return_value = _ok_response({"response": "ok"})
            result = await enabled_gateway.handle(make_message(sender, text, message_id))
        assert result.success is True
        return mock_post.await_args.kwargs

    joe = await route("+15551234567", "What is the plan?", "msg-joe-simple")
    beth = await route("+15557654321", "What is the plan?", "msg-beth-simple")

    for kwargs in (joe, beth):
        assert kwargs["json"]["text"] == "What is the plan?"
        assert kwargs["json"]["channel_metadata"]["provider"] == "auto"
        assert kwargs["json"]["channel_metadata"].get("task_type") is None
        assert kwargs["json"]["channel_metadata"]["tools_required"] is False

    assert joe["headers"]["X-Freyja-Agent-Id"] == "cloyd-gibbler"
    assert joe["headers"]["X-Freyja-Account-Owner"] == "person:joe"
    assert beth["headers"]["X-Freyja-Agent-Id"] == "benedict"
    assert beth["headers"]["X-Freyja-Account-Owner"] == "person:beth"


@pytest.mark.asyncio
async def test_family_alias_routes_to_freyja_household_agent(enabled_gateway):
    enabled_gateway._allowed_identities = parse_allowed_senders("family=+15551234567", "signal")
    enabled_gateway._allowed_senders = set(enabled_gateway._allowed_identities)
    message = make_message("+15551234567", "House status please", "msg-house")

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = _ok_response({"response": "House is quiet"})
        result = await enabled_gateway.handle(message)

    assert result.success is True
    payload = mock_post.await_args.kwargs["json"]
    headers = mock_post.await_args.kwargs["headers"]
    assert payload["text"] == "House status please"
    assert payload["channel_metadata"]["privacy"] == "private"
    assert payload["channel_metadata"]["tools_required"] is False
    assert headers["X-Freyja-Client-Subject"] == "agent:freyja"
    assert headers["X-Freyja-Account-Owner"] == "person:family"
    assert headers["X-Freyja-Agent-Id"] == "freyja"


@pytest.mark.asyncio
async def test_cloyd_coding_request_uses_local_reasoning_and_tools(enabled_gateway):
    enabled_gateway._allowed_identities = parse_allowed_senders(
        "joe=+15551234567",
        "signal",
    )
    enabled_gateway._allowed_senders = set(enabled_gateway._allowed_identities)
    message = make_message(
        "+15551234567",
        "Cloyd, fix this test and run pytest",
        "msg-cloyd-code",
    )

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = _ok_response({"response": "I inspected the failure."})
        result = await enabled_gateway.handle(message)

    assert result.success is True
    payload = mock_post.await_args.kwargs["json"]
    assert payload["channel_metadata"]["provider"] == "local_reasoning"
    assert payload["channel_metadata"]["task_type"] == "coding"
    assert payload["channel_metadata"]["tools_required"] is True
    assert "SIGNAL CODING REQUEST CONTEXT" in payload["text"]
    assert "Director owns final routing and agent identity." in payload["text"]


@pytest.mark.asyncio
async def test_non_cloyd_coding_words_do_not_grant_coder_mode(enabled_gateway):
    enabled_gateway._allowed_identities = parse_allowed_senders(
        "beth=+15557654321",
        "signal",
    )
    enabled_gateway._allowed_senders = set(enabled_gateway._allowed_identities)
    message = make_message(
        "+15557654321",
        "Can you run pytest?",
        "msg-beth-code",
    )

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = _ok_response({"response": "No coder access."})
        result = await enabled_gateway.handle(message)

    assert result.success is True
    payload = mock_post.await_args.kwargs["json"]
    assert payload["channel_metadata"]["provider"] == "auto"
    assert payload["channel_metadata"]["tools_required"] is False
    assert "CLOYD LOCAL CODER MODE" not in payload["text"]


@pytest.mark.asyncio
async def test_reminder_feedback_is_handled_locally_before_director(enabled_gateway, tmp_path, monkeypatch):
    from connectors.signal.gateway import settings, gmail_settings
    monkeypatch.setattr(settings, "gmail_reminder_store_path", str(tmp_path / "reminders.sqlite3"))
    monkeypatch.setattr(gmail_settings, "gmail_inbox_owner", "joe")
    enabled_gateway._allowed_identities = parse_allowed_senders("joe=+15551234567", "signal")
    enabled_gateway._allowed_senders = set(enabled_gateway._allowed_identities)
    message = make_message(
        "+15551234567",
        "Dumpster is picked up. I don't need Card Member newsletter reminders ever.",
        "msg-reminder-feedback",
    )

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = _ok_response({"response": "Saved."})
        result = await enabled_gateway.handle(message)

    assert result.success is True
    mock_post.assert_not_awaited()
    assert "match" in result.text.lower()


@pytest.mark.asyncio
async def test_non_owner_cannot_use_local_reminder_feedback(enabled_gateway):
    enabled_gateway._allowed_identities = parse_allowed_senders("beth=+15551234567", "signal")
    with patch("connectors.signal.gateway.ReminderFeedbackProcessor") as feedback, \
            patch("httpx.AsyncClient.post", new_callable=AsyncMock) as post:
        post.return_value = _ok_response({"response": "Forwarded through authorization."})
        await enabled_gateway.handle(make_message("+15551234567", "The invoice is paid", "non-owner"))
    feedback.assert_not_called()
    post.assert_awaited_once()


@pytest.mark.asyncio
async def test_scheduled_reminder_request_requires_tools(enabled_gateway):
    message = make_message(
        "+15551234567",
        "Change my medication reminder to 1 PM",
        "msg-scheduled-reminder",
    )

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = _ok_response({"response": "Changed after tool success."})
        result = await enabled_gateway.handle(message)

    assert result.success is True
    payload = mock_post.await_args.kwargs["json"]
    assert payload["channel_metadata"]["tools_required"] is True
    assert "SCHEDULED REMINDER MODE" in payload["text"]


@pytest.mark.asyncio
async def test_junk_request_requires_exact_email_tool_workflow(enabled_gateway):
    message = make_message(
        "+15551234567",
        "That Card Member newsletter is junk; move it to spam.",
        "msg-junk-email",
    )

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = _ok_response({"response": "Moved after tool success."})
        result = await enabled_gateway.handle(message)

    assert result.success is True
    payload = mock_post.await_args.kwargs["json"]
    assert payload["channel_metadata"]["tools_required"] is True
    assert "EMAIL JUNK MODE" in payload["text"]
    assert "never guess" in payload["text"]
