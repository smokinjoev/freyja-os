"""Install local media profiles through Open WebUI models, preserving history and grants."""
import asyncio
import json
from pathlib import Path
import sqlite3
import time

from open_webui.models.models import ModelForm, Models
from open_webui.models.tools import ToolForm, ToolMeta, Tools
from open_webui.utils.plugin import load_tool_module_by_id
from open_webui.utils.tools import get_tool_specs


async def main():
    database = Path("/app/backend/data/webui.db")
    backup = database.parent / "backups" / f"before-local-media-{time.time_ns()}.db"
    backup.parent.mkdir(exist_ok=True)
    with sqlite3.connect(database) as source, sqlite3.connect(backup) as destination:
        source.backup(destination)
        owner = source.execute("select id from user where role='admin' order by created_at limit 1").fetchone()[0]
    reference = await Models.get_model_by_id("agent/freyja")
    grants = [g.model_dump() for g in reference.access_grants]
    grants = [{k:g[k] for k in ("principal_type", "principal_id", "permission")} for g in grants]
    tool_id = "local_media"
    content = Path(__file__).with_name("local_media_tools.py").read_text()
    module, manifest, _ = await load_tool_module_by_id(tool_id, content=content)
    specs = get_tool_specs(module)
    if await Tools.get_tool_by_id(tool_id):
        raise RuntimeError("local_media already exists; review before replacing")
    form = ToolForm(id=tool_id, name="Local Media Generation", content=content,
                    meta=ToolMeta(description="Local PNG images and WAV narration, music and effects on Vulcan.", manifest=manifest),
                    access_grants=grants)
    tool = await Tools.insert_new_tool(owner, form, specs)
    assert tool
    shared = ("All generation is local on Vulcan. Use the generation tools to actually create files. "
              "Never claim success without an ok tool result. Include the exact returned Markdown in your answer. "
              "Run only one generation at a time. If busy or failed, explain the error without inventing a file. "
              "Use a clear English generation prompt. Do not invoke unrelated household tools. ")
    profiles = [
        ("agent/image-studio", "Image Studio", "Create images locally: illustrations, concepts and 512×512 PNGs.",
         shared + "You are Image Studio. Help develop visual ideas, then call generate_image when asked to create an image. "
         "Expand brief prompts into concrete descriptions of subject, composition, lighting and style. "
         "Use a new seed for requested variations. This model generates images; it does not edit uploaded images or reliably typeset text.",
         ["Create a watercolor fox in an autumn forest", "Make a retro space travel poster without lettering"]),
        ("agent/audio-studio", "Audio Studio", "Create local narration, short instrumental music and sound effects as WAV files.",
         shared + "You are Audio Studio. Use generate_speech for exact spoken English text, generate_music for instrumental clips, "
         "and generate_sound_effect for ambience and effects. Speech voices are lessac and amy. "
         "Music and effects are limited to 3–15 seconds per clip. Do not promise full songs, reliable sung lyrics, voice cloning or audio editing. "
         "Choose sensible defaults and generate when requested; ask only if missing details are essential.",
         ["Create 8 seconds of mellow jazz piano", "Say Welcome home in the amy voice", "Make a gentle rain and distant thunder sound"]),
    ]
    for model_id, name, description, system, prompts in profiles:
        if await Models.get_model_by_id(model_id):
            raise RuntimeError(f"Profile {model_id} already exists; review before replacing")
        form = ModelForm(id=model_id, base_model_id="qwen3.8:27b", name=name,
            params={"system": system, "temperature": 0.6, "function_calling": "native", "stream": True},
            meta={"description": description, "toolIds": [tool_id],
                  "capabilities": {"function_calling": True, "tools": True, "vision": False},
                  "suggestion_prompts": [{"content": x} for x in prompts],
                  "tags": [{"name": "local-media"}]}, access_grants=grants)
        result = await Models.insert_new_model(form, owner)
        assert result
        print("Created", model_id, name)
    print(json.dumps({"backup": str(backup), "tool_functions": [s['name'] for s in specs]}))


if __name__ == "__main__":
    asyncio.run(main())
