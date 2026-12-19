import re
from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class FastDestination(StrEnum):
    WEATHER = "weather"
    CALENDAR_TODAY = "calendar_today"
    HOME_READ = "home_read"
    HOME_CONTROL = "home_control"
    MEMORY_READ = "memory_read"
    GREETING = "greeting"
    JOB_STATUS = "job_status"
    VULCAN = "vulcan"


class FastDispatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    destination: FastDestination
    reason: str


_GREETING = re.compile(
    r"^(?:hi|hello|hey|good (?:morning|afternoon|evening)|are you there|thanks|thank you)[!.? ]*$",
    re.IGNORECASE,
)
_JOB_STATUS = re.compile(
    r"\b(?:job status|vulcan status|is vulcan (?:done|finished|still working)|check (?:that|the) job)\b",
    re.IGNORECASE,
)


def classify_fast_destination(prompt: str) -> FastDispatch:
    """Return one conservative, code-only destination.

    Order matters. Mutating home commands are checked before reads, and every
    uncertain request falls through to Vulcan. This function never calls a
    model and never selects an individual tool.
    """

    normalized = " ".join(prompt.strip().split())
    lowered = normalized.lower()

    if not normalized:
        return FastDispatch(destination=FastDestination.VULCAN, reason="empty request")
    if _GREETING.fullmatch(normalized):
        return FastDispatch(destination=FastDestination.GREETING, reason="exact social reflex")
    if _JOB_STATUS.search(normalized):
        return FastDispatch(destination=FastDestination.JOB_STATUS, reason="explicit job status request")
    if (
        ("weather" in lowered or "forecast" in lowered)
        and not any(
            marker in lowered
            for marker in ("explain", "summarize", "write", "story", "model", "database", "email about")
        )
    ):
        return FastDispatch(destination=FastDestination.WEATHER, reason="explicit weather keyword")
    if (
        "today" in lowered
        and any(word in lowered for word in ("calendar", "schedule", "agenda"))
        and any(word in lowered for word in ("what", "what's", "whats", "show", "list", "read", "anything"))
    ):
        return FastDispatch(destination=FastDestination.CALENDAR_TODAY, reason="explicit calendar read")
    if "downstairs" in lowered and "light" in lowered:
        advisory = any(
            re.search(rf"\b{word}\b", lowered)
            for word in ("should", "could", "would", "when", "why", "whether", "if")
        )
        if not advisory and any(phrase in lowered for phrase in ("turn off", "switch off", "shut off")):
            return FastDispatch(destination=FastDestination.HOME_CONTROL, reason="explicit supported home command")
        if any(word in lowered for word in ("status", "check", "turned on", "left on", "are the", "is the")):
            return FastDispatch(destination=FastDestination.HOME_READ, reason="explicit supported home read")
    if (
        any(word in lowered for word in ("remember", "memory", "preference", "preferences"))
        and any(word in lowered for word in ("what", "what's", "whats", "show", "list", "recall", "read"))
    ):
        return FastDispatch(destination=FastDestination.MEMORY_READ, reason="explicit memory read")
    return FastDispatch(destination=FastDestination.VULCAN, reason="no exact fast-path match")
