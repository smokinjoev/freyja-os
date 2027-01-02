import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock

import pytest


@pytest.fixture
def installer(monkeypatch):
    # The installer normally runs inside the Open WebUI container.
    for name in ("open_webui", "open_webui.models", "open_webui.models.tools",
                 "open_webui.utils", "open_webui.utils.plugin", "open_webui.utils.tools"):
        monkeypatch.setitem(sys.modules, name, ModuleType(name))
    tools = sys.modules["open_webui.models.tools"]
    tools.ToolForm = tools.ToolMeta = object
    tools.Tools = SimpleNamespace(get_tool_by_id=AsyncMock())
    sys.modules["open_webui.utils.plugin"].load_tool_module_by_id = AsyncMock()
    sys.modules["open_webui.utils.tools"].get_tool_specs = lambda module: []
    path = Path(__file__).resolve().parents[1] / "ops/openwebui/upsert_household_live_tools.py"
    spec = importlib.util.spec_from_file_location("household_installer", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "upsert_tool", AsyncMock())
    return module


@pytest.mark.asyncio
async def test_default_refresh_preserves_installed_apple_implementation(installer):
    installer.Tools.get_tool_by_id.return_value = SimpleNamespace(content="local implementation")
    await installer.main([])
    assert [call.args[0] for call in installer.upsert_tool.await_args_list] == ["weather", "home_assistant"]


@pytest.mark.asyncio
async def test_default_refresh_installs_missing_apple_tool(installer):
    installer.Tools.get_tool_by_id.return_value = None
    await installer.main([])
    assert [call.args[0] for call in installer.upsert_tool.await_args_list] == list(installer.TOOLS)


@pytest.mark.asyncio
async def test_named_refresh_updates_only_selected_tool(installer):
    await installer.main(["--tool", "weather", "--tool", "weather"])
    installer.upsert_tool.assert_awaited_once_with("weather", *installer.TOOLS["weather"])
    installer.Tools.get_tool_by_id.assert_not_awaited()
