from __future__ import annotations

from pathlib import Path

import yaml


CONFIG = Path(__file__).resolve().parents[1] / "config" / "open-webui-home-agents.yaml"
CONTRACT = Path(__file__).resolve().parents[1] / "docs" / "operations" / "cloyd-runtime-contract.md"


def test_open_webui_home_agents_are_secret_free_and_complete() -> None:
    payload = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))

    assert payload["secrets_included"] is False
    assert set(payload["model_profiles"]) == {"fast_chat", "strong_reasoning", "vision_documents", "coding"}
    agents = {agent["id"]: agent for agent in payload["agents"]}
    assert set(agents) == {"freyja", "cloyd", "smith", "benedict", "agent-44", "jenna"}
    assert "token" not in str(payload).lower()
    assert "api_key" not in str(payload).lower()


def test_benedict_and_child_agents_are_constrained() -> None:
    agents = {
        agent["id"]: agent
        for agent in yaml.safe_load(CONFIG.read_text(encoding="utf-8"))["agents"]
    }

    benedict = agents["benedict"]
    assert benedict["memory_policy"]["cloud_fallback"] == "forbidden"
    assert "restricted:benedict" in benedict["permitted_knowledge"]
    assert "cloud_fallback" in benedict["tools"]["deny"]
    assert "personal:joe" in benedict["tools"]["deny"]

    for child_id in ("agent-44", "jenna"):
        child = agents[child_id]
        assert "messaging.send" in child["tools"]["deny"]
        assert "home.device_action" in child["tools"]["deny"]
        assert not child["tools"]["confirm"]


def test_agent_smith_uses_monitored_coding_jobs() -> None:
    agents = {
        agent["id"]: agent
        for agent in yaml.safe_load(CONFIG.read_text(encoding="utf-8"))["agents"]
    }

    smith = agents["smith"]
    assert smith["display_name"] == "Agent Smith"
    assert smith["purpose"] == "Joe's coding assistant."
    assert smith["model_profile"] == "coding"
    assert "cloyd_smith.submit" in smith["system_prompt"]
    assert "cloyd_smith.status" in smith["system_prompt"]
    assert "cloyd_smith.follow_up" in smith["system_prompt"]
    assert smith["tools"]["allow"] == ["cloyd_smith.status"]
    assert set(smith["tools"]["coding"]) == {
        "cloyd_smith.submit", "cloyd_smith.stop", "cloyd_smith.retry",
        "cloyd_smith.mark_done", "cloyd_smith.mark_blocked",
        "cloyd_smith.follow_up", "cloyd_smith.replace",
    }
    assert smith["tools"]["confirm"] == []
    assert {
        "calendar.create",
        "reminders.create",
        "messaging.send",
        "home.device_action",
        "cloud_fallback",
    }.issubset(set(smith["tools"]["deny"]))


def test_cloyd_delegates_coding_to_agent_smith() -> None:
    agents = {
        agent["id"]: agent
        for agent in yaml.safe_load(CONFIG.read_text(encoding="utf-8"))["agents"]
    }

    cloyd = agents["cloyd"]
    assert cloyd["model_profile"] == "strong_reasoning"
    assert "planning brain" in cloyd["system_prompt"]
    assert "single active Iris OpenCode worker" in cloyd["system_prompt"]
    assert "one bounded OpenCode/Cloyd-Smith worker path" in cloyd["system_prompt"]
    assert "family webpage" in cloyd["system_prompt"]
    assert "cloyd-dashboard-web" in cloyd["system_prompt"]
    assert "/home/joe/cloyd-services/dashboard" in cloyd["system_prompt"]
    assert "Direct OpenCode tools are only for single-turn status" in cloyd["system_prompt"]
    assert "iterative, exploratory, background" in cloyd["system_prompt"]
    assert "durable Cloyd-Smith loop" in cloyd["system_prompt"]
    assert "http://100.115.228.56:8000/agent-runs" in cloyd["system_prompt"]
    assert "Never leave a direct OpenCode tool call without a visible final answer" in cloyd["system_prompt"]
    assert "may outlive the browser connection" in cloyd["system_prompt"]
    assert "job ledger" in cloyd["system_prompt"]
    assert "games/<slug>/index.html" in cloyd["system_prompt"]
    assert "instead of asking through a form" in cloyd["system_prompt"]
    assert "status telemetry is unknown, say unknown" in cloyd["system_prompt"]
    assert "show the diff" in cloyd["system_prompt"]
    assert "verify the served page" in cloyd["system_prompt"]
    assert "freyja_home_memory" in cloyd["system_prompt"]
    assert "Never report success from an edit command alone" in cloyd["system_prompt"]
    assert "opencode.status" in cloyd["tools"]["allow"]
    assert "cloyd_smith.status" in cloyd["tools"]["allow"]
    assert set(cloyd["tools"]["coding"]) == {
        "opencode.run",
        "opencode.start",
        "opencode.send",
        "opencode.shell",
        "opencode.stop",
        "cloyd_smith.submit",
        "cloyd_smith.record",
        "cloyd_smith.stop",
        "cloyd_smith.retry",
        "cloyd_smith.mark_done",
        "cloyd_smith.mark_blocked",
        "cloyd_smith.follow_up",
        "cloyd_smith.replace",
    }
    assert {
        "children.admin",
        "cloud_fallback",
        "unrestricted_shell",
        "reminders.create",
        "home.device_action",
    }.issubset(set(cloyd["tools"]["deny"]))
    assert set(cloyd["tools"]["confirm"]) == {
        "calendar.create",
        "apple.messages.send",
        "apple.music.write",
        "shortcuts.run",
    }


def test_cloyd_runtime_contract_is_compact_and_actionable() -> None:
    text = CONTRACT.read_text(encoding="utf-8")

    assert len(text) < 2500
    assert "Cloyd is Joe's technical brain" in text
    assert "single active Iris OpenCode worker" in text
    assert "qwen3.8:27b" in text
    assert "http://100.115.228.56:4097" in text
    assert "cloyd-dashboard-web" in text
    assert "/home/joe/cloyd-services/dashboard/index.html" in text
    assert "Do not use sub-agent or handoff-chat loops" in text
    assert "Every Qwen Code prompt must include a hard action budget" in text
    assert "Default budget for read-only checks: at most 3 runtime actions" in text
    assert "detached supervision" in text
    assert "iterative or exploratory coding tasks" in text
    assert "Receipt: answer immediately with the job id and monitor URL" in text
    assert "Always finish with a visible answer" in text
    assert "not done yet" in text
    assert "browser, iPad, or OpenWebUI stream disconnects" in text
    assert "If output repeats the same conclusion twice" in text
    assert "A command finishing is not by itself completion" in text
