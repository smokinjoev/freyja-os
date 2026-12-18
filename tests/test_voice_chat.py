from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

import freyja.voice_chat as voice_chat


@pytest.mark.parametrize(
    "prompt",
    [
        "Tell me a short joke.",
        "Why is the sky blue?",
        "Good morning, how are you?",
    ],
)
def test_basic_voice_prompt_accepts_conversation(prompt: str) -> None:
    assert voice_chat.is_basic_voice_prompt(prompt) is True


@pytest.mark.parametrize(
    "prompt",
    [
        "What is on the calendar today?",
        "Will it rain tomorrow?",
        "Turn off the kitchen lights.",
        "Check the Docker service.",
        "Send Beth a message.",
    ],
)
def test_basic_voice_prompt_escalates_live_or_action_requests(prompt: str) -> None:
    assert voice_chat.is_basic_voice_prompt(prompt) is False


@pytest.mark.asyncio
async def test_basic_voice_response_uses_small_prompt_without_tools(monkeypatch) -> None:
    chat = AsyncMock(
        return_value={
            "model": "qwen2.5:7b",
            "message": {"content": "Hello there."},
            "observability": {"latency_ms": 120, "prompt_tokens": 42, "generated_tokens": 4},
        }
    )
    monkeypatch.setattr(voice_chat.OllamaClient, "chat", chat)

    result = await voice_chat.basic_voice_response("Hello")

    assert result["ok"] is True
    assert result["response"] == "Hello there."
    kwargs = chat.await_args.kwargs
    assert kwargs["tools"] == []
    assert kwargs["tools_required"] is False
    assert kwargs["system_prompt"] == voice_chat.VOICE_SYSTEM_PROMPT
