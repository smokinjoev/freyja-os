"""Local image, narration, instrumental music and sound-effect generation."""
import asyncio
import io
import json
from pathlib import Path
import uuid

from fastapi import Request
import httpx


class Tools:
    async def _generate(self, kind, prompt, seconds, seed, voice, request, emitter):
        if not isinstance(request, Request):
            return json.dumps({"ok": False, "error": "An authenticated Open WebUI request is required."})
        user = getattr(request.state, "user", None)
        user_id = getattr(user, "id", None)
        if not user_id:
            return json.dumps({"ok": False, "error": "Authenticated user is missing."})
        if emitter:
            await emitter({"type": "status", "data": {"description": "Generating locally on Vulcan…", "done": False}})
        try:
            token = Path("/app/backend/data/secrets/local-media-key").read_text().strip()
            async with httpx.AsyncClient(timeout=920, trust_env=False) as client:
                response = await client.post("http://100.94.80.21:8890/generate",
                    headers={"Authorization": "Bearer " + token},
                    json={"kind": kind, "prompt": prompt, "seconds": seconds, "seed": seed, "voice": voice})
                if response.status_code != 200:
                    try:
                        reason = response.json().get("detail", "Local generation failed.")
                    except ValueError:
                        reason = "Local generation service returned an error."
                    return json.dumps({"ok": False, "error": reason})
            from open_webui.models.files import FileForm, Files
            from open_webui.storage.provider import Storage
            file_id = str(uuid.uuid4())
            extension, mime = ("png", "image/png") if kind == "image" else ("wav", "audio/wav")
            filename = f"local-{kind}-{file_id}.{extension}"
            _, path = await asyncio.to_thread(Storage.upload_file, io.BytesIO(response.content), filename, {})
            record = await Files.insert_new_file(user_id, FileForm(
                id=file_id, filename=filename, path=path,
                meta={"name": filename, "content_type": mime, "size": len(response.content)},
                data={"generated_locally": True, "kind": kind},
            ))
            if not record:
                await asyncio.to_thread(Storage.delete_file, path)
                raise RuntimeError("Could not save the generated file.")
            url = f"/api/v1/files/{file_id}/content"
            markdown = f"![Generated image]({url})" if kind == "image" else f"[Play or download {kind}]({url})"
            return json.dumps({"ok": True, "kind": kind, "file_id": file_id, "url": url,
                               "markdown": markdown, "local_only": True,
                               "instruction": "Include this exact Markdown link in your answer."})
        except (OSError, httpx.HTTPError, RuntimeError):
            return json.dumps({"ok": False, "error": "Local generation or file storage is unavailable. No result is confirmed."})
        finally:
            if emitter:
                await emitter({"type": "status", "data": {"description": "Local generation request finished", "done": True}})

    async def generate_image(self, prompt: str, seed: int = 42, __request__: Request = None, __event_emitter__=None) -> str:
        """Generate a local 512×512 PNG from a detailed English visual description. Use a different seed for variations. Takes up to several minutes."""
        return await self._generate("image", prompt, 8, seed, "lessac", __request__, __event_emitter__)

    async def generate_speech(self, text: str, voice: str = "lessac", __request__: Request = None, __event_emitter__=None) -> str:
        """Speak exact English text, up to 3000 characters, as a local WAV. Voices: lessac or amy. No voice cloning or singing."""
        return await self._generate("speech", text, 8, 42, voice, __request__, __event_emitter__)

    async def generate_music(self, prompt: str, seconds: int = 8, seed: int = 42, __request__: Request = None, __event_emitter__=None) -> str:
        """Generate a local 3–15 second instrumental WAV. Describe genre, instruments, tempo and mood. No reliable lyrics or vocal songs. Takes several minutes."""
        return await self._generate("music", prompt, seconds, seed, "lessac", __request__, __event_emitter__)

    async def generate_sound_effect(self, prompt: str, seconds: int = 8, seed: int = 42, __request__: Request = None, __event_emitter__=None) -> str:
        """Generate a local 3–15 second sound-effect or ambience WAV. Describe audible events, setting and texture. Takes several minutes."""
        return await self._generate("sound", prompt, seconds, seed, "lessac", __request__, __event_emitter__)
