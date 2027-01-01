"""Authenticated, serialized local generation; workers release model RAM on exit."""
import hmac
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

app = FastAPI(title="Freyja Local Media", docs_url=None, redoc_url=None)
gate = threading.Lock()
ROOT = Path(__file__).resolve().parent


def authenticate(authorization: str = Header(default="")):
    token = os.environ.get("MEDIA_API_KEY", "")
    if not token or not hmac.compare_digest(authorization, "Bearer " + token):
        raise HTTPException(401, "Authentication required")


class Generate(BaseModel):
    kind: Literal["image", "speech", "music", "sound"]
    prompt: str = Field(min_length=1, max_length=3000)
    seconds: int = Field(default=8, ge=3, le=15)
    seed: int = Field(default=42, ge=0, le=2147483647)
    voice: Literal["lessac", "amy"] = "lessac"


@app.get("/health", dependencies=[Depends(authenticate)])
def health():
    return {"ok": True, "local_only": True, "busy": gate.locked(),
            "capabilities": ["image", "speech", "music", "sound"]}


@app.post("/generate", dependencies=[Depends(authenticate)])
def generate(body: Generate):
    if not gate.acquire(blocking=False):
        raise HTTPException(409, "Another local generation is running. Try again after it finishes.")
    directory = Path(tempfile.mkdtemp(prefix="freyja-media-"))
    output = directory / ("image.png" if body.kind == "image" else "audio.wav")
    request = directory / "request.json"
    request.write_text(body.model_dump_json())
    request.chmod(0o600)
    try:
        result = subprocess.run(
            [sys.executable, str(ROOT / "worker.py"), str(request), str(output)],
            capture_output=True, text=True, timeout=900,
            env={**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
                 "HF_HUB_DISABLE_TELEMETRY": "1", "OMP_NUM_THREADS": "4"},
        )
        if result.returncode or not output.exists():
            # Prompts and raw model errors stay out of the public response.
            error = directory / "error.log"
            error.write_text(result.stderr[-12000:])
            error.chmod(0o600)
            print(f"Generation failed; private diagnostics: {error}", flush=True)
            raise HTTPException(500, "Local generation failed; please report this to the administrator.")
        return FileResponse(output, media_type="image/png" if body.kind == "image" else "audio/wav",
                            filename=output.name, background=BackgroundTask(cleanup, directory))
    except subprocess.TimeoutExpired:
        cleanup(directory)
        raise HTTPException(504, "Local generation exceeded 15 minutes.")
    finally:
        gate.release()


def cleanup(directory):
    import shutil
    shutil.rmtree(directory, ignore_errors=True)
