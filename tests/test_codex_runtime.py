from __future__ import annotations

import subprocess

import pytest

import freyja.tools.codex_runtime as codex_runtime
from freyja.config import settings
from freyja.tools.codex_runtime import _codex_health, register_codex_tools
from freyja.tools.models import ToolExecutionRequest
from freyja.tools.registry import ToolRegistry


@pytest.mark.asyncio
async def test_codex_health_reports_authenticated_runtime(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "codex_bin", "codex")
    monkeypatch.setattr(settings, "codex_home", str(tmp_path / "codex-home"))
    monkeypatch.setattr(codex_runtime.shutil, "which", lambda _name: "/usr/local/bin/codex")

    def fake_run(*args: str, timeout_seconds: float = 15.0):
        if args == ("--version",):
            return subprocess.CompletedProcess(args, 0, "codex-cli 0.155.1\n", "")
        assert args == ("login", "status")
        return subprocess.CompletedProcess(args, 0, "Logged in using ChatGPT\n", "")

    monkeypatch.setattr(codex_runtime, "_run_codex", fake_run)
    result = await _codex_health(
        ToolExecutionRequest(tool_name="codex_health", arguments={"directory": str(tmp_path)}, actor="test")
    )

    assert result["ok"] is True
    assert result["ready"] is True
    assert result["authenticated"] is True
    assert result["version"] == "codex-cli 0.155.1"
    assert result["working_directory"] == str(tmp_path)


@pytest.mark.asyncio
async def test_codex_health_reports_missing_binary(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "codex_bin", "codex")
    monkeypatch.setattr(codex_runtime.shutil, "which", lambda _name: None)
    result = await _codex_health(
        ToolExecutionRequest(tool_name="codex_health", arguments={"directory": str(tmp_path)}, actor="test")
    )
    assert result == {"ok": False, "ready": False, "error": "Codex executable not found: codex"}


def test_register_codex_tools() -> None:
    registry = ToolRegistry()
    register_codex_tools(registry)
    definition = registry.get_tool("codex_health")
    assert definition is not None
    assert definition.host_service == "codex"
