from unittest.mock import AsyncMock

import pytest

from freyja.config import settings
from freyja.fast_dispatch import FastDestination, classify_fast_destination
from freyja.router import RouteRequest, Router


@pytest.mark.parametrize(
    ("prompt", "destination"),
    [
        ("What's the weather in Aiken?", FastDestination.WEATHER),
        ("Show me today's calendar", FastDestination.CALENDAR_TODAY),
        ("Are the downstairs lights on?", FastDestination.HOME_READ),
        ("Turn off the downstairs lights", FastDestination.HOME_CONTROL),
        ("What preferences do you remember?", FastDestination.MEMORY_READ),
        ("Hello!", FastDestination.GREETING),
        ("Is Vulcan still working?", FastDestination.JOB_STATUS),
        ("Write a deployment plan", FastDestination.VULCAN),
        ("Email Sarah that I will be late", FastDestination.VULCAN),
        ("Remind me to call Mom", FastDestination.VULCAN),
    ],
)
def test_dispatch_matrix(prompt: str, destination: FastDestination) -> None:
    assert classify_fast_destination(prompt).destination == destination


@pytest.mark.parametrize(
    "prompt",
    [
        "Explain how weather prediction models work",
        "Design a calendar database",
        "Write a story where someone says hello",
        "Should I turn off the downstairs lights when traveling?",
        "Summarize this email about the forecast",
    ],
)
def test_ambiguous_requests_default_to_vulcan(prompt: str) -> None:
    assert classify_fast_destination(prompt).destination == FastDestination.VULCAN


async def test_fixed_dispatch_returns_greeting_without_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "freyja7_fixed_dispatch_enabled", True)
    router = Router()
    local = AsyncMock()
    heavy = AsyncMock()
    router.register_clients(local, AsyncMock())
    router.register_reasoning_client(heavy)

    result = await router.execute(RouteRequest(prompt="Hello", provider="auto"))

    assert result.decision.provider == "deterministic"
    assert result.response == "Hello. I'm here."
    local.chat.assert_not_awaited()
    heavy.chat.assert_not_awaited()


async def test_unmatched_auto_request_goes_directly_to_vulcan(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "freyja7_fixed_dispatch_enabled", True)
    router = Router()
    local = AsyncMock()
    heavy = AsyncMock()
    heavy.chat.return_value = {"message": {"content": "Vulcan response"}}
    router.register_clients(local, AsyncMock())
    router.register_reasoning_client(heavy)

    result = await router.execute(RouteRequest(prompt="Help me reason through this decision", provider="auto"))

    assert result.decision.provider == "local_reasoning"
    assert result.response == "Vulcan response"
    local.chat.assert_not_awaited()
    heavy.chat.assert_awaited_once()
