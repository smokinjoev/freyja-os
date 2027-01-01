from __future__ import annotations

import asyncio
import hashlib
import io
import json
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from transformers import AutoProcessor, MusicgenForConditionalGeneration

from open_webui.models.files import FileForm, Files
from open_webui.models.tools import ToolForm, ToolMeta, Tools
from open_webui.storage.provider import Storage
from open_webui.utils.plugin import load_tool_module_by_id
from open_webui.utils.tools import get_tool_specs

TOOL_ID = "musicgen_local"
MODEL_ID = "qwen3.8-tools:27b"
LOCAL_MODEL_ID = "local-hermes3-musicgen"
LOCAL_BASE_MODEL_ID = "hermes3:latest"
DB_PATH = Path("/app/backend/data/webui.db")
BACKUP_DIR = Path("/app/backend/data/backups")
MODEL_DIR = Path("/app/musicgen-model-cache")
MAX_PROMPT_LENGTH = 500
MODEL = None
PROCESSOR = None
GENERATION_LOCK = threading.Lock()

CONTENT = r'''"""Generate a short music track locally with MusicGen and return it as a private chat file."""

import asyncio
import hashlib
import io
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

import soundfile as sf
import torch
from transformers import AutoProcessor, MusicgenForConditionalGeneration

from open_webui.models.files import FileForm, Files
from open_webui.storage.provider import Storage

_MODEL_DIR = Path("/app/musicgen-model-cache")
_MODEL = None
_PROCESSOR = None
_GENERATION_LOCK = threading.Lock()
_MAX_PROMPT_LENGTH = 500


def _load_model():
    global _MODEL, _PROCESSOR
    if _MODEL is not None and _PROCESSOR is not None:
        return _PROCESSOR, _MODEL
    snapshots = sorted((_MODEL_DIR / "snapshots").glob("*"))
    if not snapshots:
        raise RuntimeError("MusicGen model cache is unavailable in the Open WebUI container")
    model_path = str(snapshots[-1])
    torch.set_num_threads(min(torch.get_num_threads(), 4))
    processor = AutoProcessor.from_pretrained(model_path, local_files_only=True)
    model = MusicgenForConditionalGeneration.from_pretrained(model_path, local_files_only=True)
    model.to("cpu")
    model.eval()
    _PROCESSOR, _MODEL = processor, model
    return processor, model


def _user_id(user):
    if isinstance(user, dict):
        return user.get("id") or user.get("user_id")
    return getattr(user, "id", None) or getattr(user, "user_id", None)


class Tools:
    async def generate_music(
        self,
        prompt: str,
        duration_seconds: int = 10,
        __user__: dict = None,
    ) -> str:
        """Generate a short original music track from a text prompt and return a private listen/download link.

        Args:
          prompt: Describe the genre, instruments, mood, tempo, and sound you want. Do not request a specific copyrighted recording.
          duration_seconds: Track duration from 5 to 20 seconds. MusicGen runs on Atlas CPU, so longer tracks take longer.
        """
        user_id = _user_id(__user__)
        if not user_id:
            return "Music generation needs a signed-in Open WebUI user so the audio can be saved privately."
        prompt = (prompt or "").strip()
        if not prompt:
            return "Please provide a music prompt."
        if len(prompt) > _MAX_PROMPT_LENGTH:
            return f"Please keep the music prompt under {_MAX_PROMPT_LENGTH} characters."
        try:
            duration = int(duration_seconds)
        except (TypeError, ValueError):
            return "duration_seconds must be an integer from 5 to 20."
        if duration < 5 or duration > 20:
            return "duration_seconds must be from 5 to 20. MusicGen runs locally on Atlas CPU."

        try:
            with _GENERATION_LOCK:
                processor, model = _load_model()
                inputs = processor(text=[prompt], padding=True, return_tensors="pt")
                with torch.inference_mode():
                    audio_values = model.generate(**inputs, max_new_tokens=duration * 50)
                sample_rate = int(model.config.audio_encoder.sampling_rate)
                audio = audio_values[0].detach().cpu().numpy().T
                buffer = io.BytesIO()
                sf.write(buffer, audio, sample_rate, format="WAV", subtype="PCM_16")
                wav_data = buffer.getvalue()
        except Exception as exc:
            return f"MusicGen could not generate the track ({type(exc).__name__}: {exc})."

        file_id = str(uuid.uuid4())
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        filename = f"musicgen-{stamp}.wav"
        stored_name = f"{file_id}_{filename}"
        tags = {
            "OpenWebUI-User-Id": str(user_id),
            "OpenWebUI-File-Id": file_id,
        }
        try:
            contents, file_path = await asyncio.to_thread(
                Storage.upload_file, io.BytesIO(wav_data), stored_name, tags
            )
            digest = hashlib.sha256(contents).hexdigest()
            file_item = await Files.insert_new_file(
                str(user_id),
                FileForm(
                    id=file_id,
                    filename=filename,
                    path=file_path,
                    data={},
                    meta={
                        "name": filename,
                        "content_type": "audio/wav",
                        "size": len(contents),
                        "file_hash": digest,
                        "data": {"source": "local MusicGen", "prompt": prompt},
                    },
                ),
            )
            if file_item is None:
                await asyncio.to_thread(Storage.delete_file, file_path)
                return "MusicGen made the track, but Open WebUI could not save it."
        except Exception as exc:
            return f"MusicGen made the audio, but Open WebUI could not save the file ({type(exc).__name__}: {exc})."

        link = f"/api/v1/files/{file_id}/content"
        return (
            f"Generated a {duration}-second track locally with MusicGen.\n\n"
            f"[Listen to or download the WAV]({link})\n\n"
            "This model runs on Atlas CPU, so generation can take a few minutes."
        )
'''


def backup_db() -> Path:
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    destination_dir = BACKUP_DIR / f"musicgen-local-tool-{timestamp}"
    destination_dir.mkdir(parents=True, exist_ok=False)
    destination = destination_dir / "webui.db.bak"
    source = sqlite3.connect(DB_PATH)
    target = sqlite3.connect(destination)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    return destination


async def upsert_tool(owner_id: str) -> list[str]:
    tool_instance, frontmatter, _module = await load_tool_module_by_id(TOOL_ID, content=CONTENT)
    specs = get_tool_specs(tool_instance)
    form = ToolForm(
        id=TOOL_ID,
        name="Local MusicGen",
        content=CONTENT,
        meta=ToolMeta(
            description="Generate short original music tracks locally on Atlas with MusicGen.",
            manifest=frontmatter,
            has_user_valves=False,
        ),
        access_grants=[],
    )
    existing = await Tools.get_tool_by_id(TOOL_ID)
    if existing:
        updated = await Tools.update_tool_by_id(
            TOOL_ID,
            {
                "user_id": owner_id,
                "name": form.name,
                "content": form.content,
                "specs": specs,
                "meta": form.meta.model_dump(),
                "valves": {},
            },
        )
        if updated is None:
            raise RuntimeError("failed to update the Local MusicGen tool")
    else:
        await Tools.insert_new_tool(owner_id, form, specs)
    return [spec["name"] for spec in specs]


async def main() -> None:
    backup = backup_db()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "select user_id from model where id = ?", (MODEL_ID,)
        ).fetchone()
        if row is None or not row["user_id"]:
            raise RuntimeError(f"the target workspace model {MODEL_ID} is unavailable")
        owner_id = str(row["user_id"])
        existing = conn.execute(
            "select user_id, base_model_id from model where id = ?", (LOCAL_MODEL_ID,)
        ).fetchone()
        if existing and str(existing["user_id"]) != owner_id:
            raise RuntimeError("the local MusicGen model ID is already owned by another account")
        if existing and existing["base_model_id"] != LOCAL_BASE_MODEL_ID:
            raise RuntimeError("the local MusicGen model ID already points to another base model")
    finally:
        conn.close()

    specs = await upsert_tool(owner_id)
    system_note = (
        "When the user asks you to compose, create, or generate a song or music, "
        "use the generate_music tool. Ask for a prompt only if the style or mood is unclear. "
        "Generated tracks are short and run locally on Atlas CPU."
    )
    now = int(time.time())
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "select user_id, meta, params from model where id = ?", (MODEL_ID,)
        ).fetchone()
        if row is None or str(row["user_id"]) != owner_id:
            raise RuntimeError("the target workspace model changed during setup")
        meta = json.loads(row["meta"] or "{}")
        params = json.loads(row["params"] or "{}")
        tool_ids = list(meta.get("toolIds") or meta.get("tool_ids") or [])
        if TOOL_ID not in tool_ids:
            tool_ids.append(TOOL_ID)
        meta["toolIds"] = tool_ids
        capabilities = meta.setdefault("capabilities", {})
        capabilities["function_calling"] = True
        capabilities["tools"] = True
        system = str(params.get("system") or "")
        if system_note not in system:
            params["system"] = f"{system.strip()}\n\n{system_note}".strip()
        conn.execute(
            "update model set meta = ?, params = ?, updated_at = ? where id = ?",
            (json.dumps(meta), json.dumps(params), now, MODEL_ID),
        )

        local = conn.execute(
            "select user_id, base_model_id, meta, params from model where id = ?",
            (LOCAL_MODEL_ID,),
        ).fetchone()
        if local:
            local_meta = json.loads(local["meta"] or "{}")
            local_params = json.loads(local["params"] or "{}")
        else:
            local_meta = {
                "description": "Local Atlas Hermes 3 with private MusicGen song generation.",
                "tags": ["local", "ollama", "musicgen"],
                "capabilities": {
                    "file_context": True,
                    "vision": False,
                    "file_upload": False,
                    "web_search": False,
                    "image_generation": False,
                    "code_interpreter": False,
                    "terminal": False,
                    "citations": True,
                    "status_updates": True,
                    "memory": True,
                    "builtin_tools": True,
                },
            }
            local_params = {"temperature": 0.4, "top_p": 0.9}
        local_tool_ids = list(local_meta.get("toolIds") or local_meta.get("tool_ids") or [])
        if TOOL_ID not in local_tool_ids:
            local_tool_ids.append(TOOL_ID)
        local_meta["toolIds"] = local_tool_ids
        local_capabilities = local_meta.setdefault("capabilities", {})
        local_capabilities["function_calling"] = True
        local_capabilities["tools"] = True
        local_system = str(local_params.get("system") or "")
        if system_note not in local_system:
            local_params["system"] = f"{local_system.strip()}\n\n{system_note}".strip()
        if local:
            conn.execute(
                "update model set meta = ?, params = ?, updated_at = ? where id = ?",
                (json.dumps(local_meta), json.dumps(local_params), now, LOCAL_MODEL_ID),
            )
        else:
            conn.execute(
                "insert into model (id, user_id, base_model_id, name, params, meta, updated_at, created_at, is_active) values (?, ?, ?, ?, ?, ?, ?, ?, 1)",
                (
                    LOCAL_MODEL_ID,
                    owner_id,
                    LOCAL_BASE_MODEL_ID,
                    "Atlas Local Hermes 3 + MusicGen",
                    json.dumps(local_params),
                    json.dumps(local_meta),
                    now,
                    now,
                ),
            )
        conn.commit()
    finally:
        conn.close()
    print(json.dumps({"ok": True, "tool": TOOL_ID, "models": [MODEL_ID, LOCAL_MODEL_ID], "specs": specs, "backup": str(backup)}))

if __name__ == "__main__":
    asyncio.run(main())
