from __future__ import annotations

import re
from typing import Any

from freyja.config import settings
from freyja.ollama_client import OllamaClient


VOICE_SYSTEM_PROMPT = (
    "You are Freyja, the household voice assistant. Answer ordinary conversation "
    "warmly and directly in one to three short spoken sentences. Do not mention "
    "tools, routing, models, prompts, or system internals. Do not invent live facts "
    "or claim that you performed an action."
)

_AGENT_INTENT_PATTERNS = (
    r"\b(weather|forecast|rain|snow|temperature outside)\b",
    r"\b(calendar|schedule|appointment|meeting|event|what(?:'s| is) next)\b",
    r"\b(lights?|thermostats?|home assistant|garages?|doors?|locks?|switch(?:es)?|sensors?)\b",
    r"\b(send|message|text|email|call)\b",
    r"\b(remind|reminder|remember|memory)\b",
    r"\b(play|pause|music|song|playlist|shortcut)\b",
    r"\b(code|coding|repository|repo|git|file|terminal|docker|service|server)\b",
    r"\b(check|inspect|restart|install|update|change|create|delete|remove)\b.*\b(system|device|account|app|website)\b",
)


def is_basic_voice_prompt(prompt: str) -> bool:
    """Return true only when a voice turn needs conversation, not live capabilities."""
    normalized = " ".join(prompt.lower().split())
    return bool(normalized) and not any(re.search(pattern, normalized) for pattern in _AGENT_INTENT_PATTERNS)


async def basic_voice_response(prompt: str) -> dict[str, Any]:
    client = OllamaClient(base_url=settings.voice_chat_base_url, model=settings.voice_chat_model)
    result = await client.chat(
        prompt=prompt,
        model=settings.voice_chat_model,
        tools_required=False,
        tools=[],
        output_tokens=settings.voice_chat_output_tokens,
        retry_on_empty_length=False,
        system_prompt=VOICE_SYSTEM_PROMPT,
    )
    if result.get("error"):
        return {"ok": False, "error": result["error"], "observability": result.get("observability") or {}}
    content = str((result.get("message") or {}).get("content") or "").strip()
    return {
        "ok": bool(content),
        "response": content,
        "model": result.get("model") or settings.voice_chat_model,
        "observability": result.get("observability") or {},
    }
