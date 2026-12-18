from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from freyja.config import settings
from freyja.tools.models import ToolDefinition, ToolExecutionRequest, ToolRiskLevel
from freyja.tools.registry import ToolRegistry


def _run_codex(*args: str, timeout_seconds: float = 15.0) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    if settings.codex_home:
        env["CODEX_HOME"] = str(Path(settings.codex_home).expanduser())
    return subprocess.run(
        [settings.codex_bin, *args], capture_output=True, check=False,
        env=env, text=True, timeout=timeout_seconds,
    )


async def _codex_health(request: ToolExecutionRequest) -> dict[str, Any]:
    """Report whether Codex is ready without starting a task."""
    args = request.arguments or {}
    directory = Path(str(args.get("directory") or settings.repository_root)).expanduser()
    executable = shutil.which(settings.codex_bin)
    if executable is None:
        return {"ok": False, "ready": False, "error": f"Codex executable not found: {settings.codex_bin}"}
    if not directory.is_dir():
        return {
            "ok": False, "ready": False, "executable": executable,
            "error": f"Codex working directory does not exist: {directory}",
        }
    try:
        version = _run_codex("--version", timeout_seconds=5)
        auth = _run_codex("login", "status", timeout_seconds=10)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {
            "ok": False, "ready": False, "executable": executable,
            "working_directory": str(directory),
            "error": f"Codex readiness check failed: {exc}",
        }
    version_text = (version.stdout or version.stderr).strip()
    auth_text = (auth.stdout or auth.stderr).strip()
    authenticated = auth.returncode == 0 and "logged in" in auth_text.lower()
    ready = version.returncode == 0 and authenticated
    return {
        "ok": ready, "ready": ready, "authenticated": authenticated,
        "executable": executable, "version": version_text,
        "working_directory": str(directory), "auth_status": auth_text,
    }


def register_codex_tools(registry: ToolRegistry) -> None:
    definition = ToolDefinition(
        name="codex_health",
        description="Check whether the local Codex coding worker is installed, authenticated, and ready for a repository.",
        input_schema={"type": "object", "properties": {"directory": {"type": "string"}}},
        output_schema={"type": "object", "properties": {}},
        risk_level=ToolRiskLevel.READ_ONLY,
        host_service="codex",
        tags=["codex", "coding", "status"],
    )
    if registry.get_tool(definition.name) is None:
        registry.register(definition, _codex_health)
