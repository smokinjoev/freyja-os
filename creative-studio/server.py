#!/usr/bin/env python3
"""Freyja Creative Studio: a simple, authenticated front end for local ComfyUI."""

from __future__ import annotations

import json
import mimetypes
import os
import random
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
COMFY_URL = os.environ.get("FREYJA_COMFY_URL", "http://127.0.0.1:8188").rstrip("/")
COMFY_ROOT = Path(os.environ.get("FREYJA_COMFY_ROOT", "/home/joe/ComfyUI"))
COMFY_PYTHON = Path(os.environ.get("FREYJA_COMFY_PYTHON", "/home/joe/ComfyUI/venv/bin/python"))
HOST = os.environ.get("FREYJA_STUDIO_HOST", "127.0.0.1")
PORT = int(os.environ.get("FREYJA_STUDIO_PORT", "8190"))
MAX_BODY = 128 * 1024
JOBS: dict[str, dict[str, Any]] = {}
JOBS_LOCK = threading.Lock()


def node(class_type: str, **inputs: Any) -> dict[str, Any]:
    return {"class_type": class_type, "inputs": inputs}


def image_prompt(data: dict[str, Any]) -> dict[str, Any]:
    width = int(data.get("width", 1024))
    height = int(data.get("height", 1024))
    seed = int(data.get("seed") or random.randrange(0, 2**32))
    positive = str(data.get("prompt", "")).strip()
    negative = str(data.get("negative", "blurry, low quality, distorted, watermark")).strip()
    return {
        "1": node("CheckpointLoaderSimple", ckpt_name="sd_xl_base_1.0.safetensors"),
        "2": node("CLIPTextEncode", text=positive, clip=["1", 1]),
        "3": node("CLIPTextEncode", text=negative, clip=["1", 1]),
        "4": node("EmptyLatentImage", width=width, height=height, batch_size=1),
        "5": node("KSampler", model=["1", 0], positive=["2", 0], negative=["3", 0],
                  latent_image=["4", 0], seed=seed, steps=24, cfg=6.5,
                  sampler_name="dpmpp_2m", scheduler="karras", denoise=1.0),
        "6": node("VAEDecode", samples=["5", 0], vae=["1", 2]),
        "7": node("SaveImage", images=["6", 0], filename_prefix="studio/image/Freyja"),
    }


def video_prompt(data: dict[str, Any], guide_image: str | None = None) -> dict[str, Any]:
    seed = int(data.get("seed") or random.randrange(0, 2**32))
    positive = str(data.get("prompt", "")).strip()
    negative = str(data.get("negative", "blurry, flicker, jitter, distorted, watermark")).strip()
    length = max(17, min(int(data.get("length", 81)), 321))
    length = 1 + round((length - 1) / 8) * 8
    fps = float(data.get("fps", 16))
    prompt = {
        "1": node("CheckpointLoaderSimple", ckpt_name="ltxv-2b-0.9.8-distilled-fp8.safetensors"),
        "2": node("CLIPLoader", clip_name="t5xxl_fp8_e4m3fn_scaled.safetensors", type="ltxv", device="default"),
        "3": node("CLIPTextEncode", text=positive, clip=["2", 0]),
        "4": node("CLIPTextEncode", text=negative, clip=["2", 0]),
        "5": node("EmptyLTXVLatentVideo", width=512, height=320, length=length, batch_size=1),
        "6": node("LTXVConditioning", positive=["3", 0], negative=["4", 0], frame_rate=fps),
        "7": node("LTXVScheduler", steps=8, max_shift=2.05, base_shift=0.95,
                  stretch=True, terminal=0.1, latent=["5", 0]),
        "8": node("KSamplerSelect", sampler_name="euler"),
        "9": node("RandomNoise", noise_seed=seed),
        "10": node("CFGGuider", model=["1", 0], positive=["6", 0], negative=["6", 1], cfg=1.0),
        "11": node("SamplerCustomAdvanced", noise=["9", 0], guider=["10", 0], sampler=["8", 0],
                   sigmas=["7", 0], latent_image=["5", 0]),
        "12": node("VAEDecode", samples=["11", 0], vae=["1", 2]),
        "13": node("CreateVideo", images=["12", 0], fps=fps, codec="h264"),
        "14": node("SaveVideo", video=["13", 0], filename_prefix="studio/video/Freyja",
                   format="mp4", **{"format.codec": "h264"}),
    }
    if guide_image:
        prompt["15"] = node("LoadImage", image=guide_image)
        prompt["16"] = node("LTXVImgToVideo", positive=["3", 0], negative=["4", 0],
                            vae=["1", 2], image=["15", 0], width=512, height=320,
                            length=length, batch_size=1, strength=0.85)
        prompt["6"]["inputs"]["positive"] = ["16", 0]
        prompt["6"]["inputs"]["negative"] = ["16", 1]
        prompt["7"]["inputs"]["latent"] = ["16", 2]
        prompt["11"]["inputs"]["latent_image"] = ["16", 2]
    return prompt


def music_prompt(data: dict[str, Any]) -> dict[str, Any]:
    seed = int(data.get("seed") or random.randrange(0, 2**32))
    duration = max(5.0, min(float(data.get("duration", 60)), 600.0))
    caption = str(data.get("prompt", "")).strip()
    lyrics = str(data.get("lyrics", "")).strip()
    return {
        "1": node("CheckpointLoaderSimple", ckpt_name="ace_music_v1_flash_int8_convrot.safetensors"),
        "2": node("TextEncodeAceMusicFlash", clip=["1", 1], caption=caption, lyrics=lyrics,
                  duration=duration, seed=seed, use_abc=True, plan_mode="generate",
                  music_temperature=1.0, music_top_k=100, music_top_p=0.95,
                  music_repetition_penalty=1.2, music_penalty_window=50,
                  abc_temperature=0.7, abc_top_k=30, abc_top_p=0.9,
                  abc_repetition_penalty=1.005, abc_penalty_window=100, loop_depth=2),
        "3": node("EmptyAceMusicFlashLatentAudio", seconds=duration, batch_size=1),
        "4": node("ConditioningZeroOut", conditioning=["2", 0]),
        "5": node("KSampler", model=["1", 0], positive=["2", 0], negative=["4", 0],
                  latent_image=["3", 0], seed=seed, steps=15, cfg=1.0,
                  sampler_name="ab3", scheduler="simple", denoise=1.0),
        "6": node("VAEDecodeAudio", samples=["5", 0], vae=["1", 2]),
        "7": node("SaveAudioAdvanced", audio=["6", 0], filename_prefix="studio/audio/Freyja",
                  format="mp3", **{"format.quality": "V0"}),
    }


BUILDERS = {"image": image_prompt, "video": video_prompt, "music": music_prompt}


def comfy(path: str, payload: dict[str, Any] | None = None) -> Any:
    body = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(f"{COMFY_URL}{path}", data=body)
    if body is not None:
        request.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


def output_from_history(history: dict[str, Any]) -> dict[str, str] | None:
    for value in history.values():
        for output in value.get("outputs", {}).values():
            for key in ("images", "videos", "audio"):
                for item in output.get(key, []):
                    if item.get("filename"):
                        query = urllib.parse.urlencode({
                            "filename": item["filename"],
                            "subfolder": item.get("subfolder", ""),
                            "type": item.get("type", "output"),
                        })
                        return {"url": f"/api/media?{query}", "kind": key.rstrip("s")}
    return None


def error_from_history(history: dict[str, Any]) -> str | None:
    """Return ComfyUI's useful execution error instead of polling forever."""
    for value in history.values():
        status = value.get("status", {})
        if status.get("status_str") != "error" and status.get("completed") is not False:
            continue
        messages = status.get("messages", [])
        for message in reversed(messages):
            if not isinstance(message, list) or len(message) < 2 or not isinstance(message[1], dict):
                continue
            detail = message[1]
            text = detail.get("exception_message") or detail.get("message")
            if text:
                return str(text).strip()
        return "ComfyUI could not complete this generation"
    return None


def output_item(history: dict[str, Any]) -> dict[str, str] | None:
    for value in history.values():
        for output in value.get("outputs", {}).values():
            for key in ("videos", "images", "audio"):
                for item in output.get(key, []):
                    if item.get("filename"):
                        return {"filename": item["filename"], "subfolder": item.get("subfolder", ""),
                                "type": item.get("type", "output"), "kind": key.rstrip("s")}
    return None


def unload_ollama_models() -> None:
    """Release chat-model VRAM before a large creative workload."""
    for port in (11434, 11436, 11437):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ps", timeout=3) as response:
                models = json.load(response).get("models", [])
            for model in models:
                name = model.get("name")
                if not name:
                    continue
                payload = json.dumps({"model": name, "keep_alive": 0}).encode()
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/generate", data=payload,
                    headers={"Content-Type": "application/json"},
                )
                urllib.request.urlopen(request, timeout=30).read()
        except Exception as exc:
            print(f"Could not unload Ollama models on port {port}: {exc}")


def wait_for_comfy(prompt_id: str, timeout: int = 7200) -> dict[str, str]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        history = comfy(f"/api/history/{urllib.parse.quote(prompt_id)}")
        item = output_item(history)
        if item:
            return item
        for value in history.values():
            status = value.get("status", {})
            if status.get("status_str") == "error" or status.get("completed") is False:
                messages = status.get("messages", [])
                raise RuntimeError(f"Segment failed: {messages[-1] if messages else 'ComfyUI error'}")
        time.sleep(2)
    raise TimeoutError("Video segment timed out")


def set_job(job_id: str, **values: Any) -> None:
    with JOBS_LOCK:
        JOBS.setdefault(job_id, {}).update(values)


def run_long_video(job_id: str, data: dict[str, Any]) -> None:
    try:
        unload_ollama_models()
        total = max(20, min(int(data.get("total_duration", 60)), 120))
        segment_seconds = int(data.get("segment_seconds", 10))
        if segment_seconds not in (5, 10, 20):
            segment_seconds = 10
        continuity = data.get("video_style") == "continuous"
        durations: list[int] = []
        remaining = total
        while remaining:
            current = min(segment_seconds, remaining)
            if current < 2:
                durations[-1] += current
                break
            durations.append(current)
            remaining -= current
        segment_paths: list[Path] = []
        guide_image: str | None = None
        input_dir = COMFY_ROOT / "input" / "studio-continuity"
        input_dir.mkdir(parents=True, exist_ok=True)
        for index, seconds in enumerate(durations, 1):
            segment_data = dict(data)
            segment_data["length"] = seconds * 16 + 1
            segment_data["seed"] = int(data.get("seed") or random.randrange(0, 2**32)) + index - 1
            response = comfy("/api/prompt", {"prompt": video_prompt(segment_data, guide_image)})
            set_job(job_id, status="working", progress=index - 1, total=len(durations),
                    message=f"Rendering segment {index} of {len(durations)}")
            item = wait_for_comfy(response["prompt_id"])
            path = COMFY_ROOT / "output" / item["subfolder"] / item["filename"]
            if not path.is_file():
                raise FileNotFoundError(f"Missing generated segment: {path.name}")
            segment_paths.append(path)
            if continuity and index < len(durations):
                frame_name = f"{job_id}-{index:02d}.png"
                frame_path = input_dir / frame_name
                subprocess.run([str(COMFY_PYTHON), str(ROOT / "video_tools.py"), "last-frame",
                                str(path), str(frame_path)], check=True, timeout=120)
                guide_image = f"studio-continuity/{frame_name}"
            set_job(job_id, progress=index, message=f"Finished segment {index} of {len(durations)}")
        output_dir = COMFY_ROOT / "output" / "studio" / "video-long"
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / f"Freyja_long_{job_id}.mp4"
        set_job(job_id, message="Joining segments into one video")
        subprocess.run([str(COMFY_PYTHON), str(ROOT / "video_tools.py"), "concat",
                        str(output_path), *map(str, segment_paths)], check=True, timeout=1800)
        query = urllib.parse.urlencode({"filename": output_path.name, "subfolder": "studio/video-long", "type": "output"})
        set_job(job_id, status="complete", progress=len(durations),
                result={"url": f"/api/media?{query}", "kind": "video"}, message="Video ready")
    except Exception as exc:
        print(f"Long video {job_id} failed: {exc}")
        set_job(job_id, status="error", error=str(exc), message="Long video failed")


class Handler(BaseHTTPRequestHandler):
    server_version = "FreyjaCreativeStudio/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"{self.address_string()} - {fmt % args}")

    def send_json(self, status: int, value: Any) -> None:
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            return self.send_file(ROOT / "index.html", "text/html; charset=utf-8")
        if parsed.path == "/app.css":
            return self.send_file(ROOT / "app.css", "text/css; charset=utf-8")
        if parsed.path == "/app.js":
            return self.send_file(ROOT / "app.js", "text/javascript; charset=utf-8")
        if parsed.path == "/health":
            try:
                stats = comfy("/api/system_stats")
                return self.send_json(200, {"ok": True, "comfy": stats.get("system", {}).get("comfyui_version")})
            except Exception as exc:
                return self.send_json(503, {"ok": False, "error": str(exc)})
        if parsed.path.startswith("/api/jobs/"):
            prompt_id = parsed.path.rsplit("/", 1)[-1]
            with JOBS_LOCK:
                local_job = dict(JOBS.get(prompt_id, {}))
            if local_job:
                return self.send_json(200, local_job)
            try:
                history = comfy(f"/api/history/{urllib.parse.quote(prompt_id)}")
                result = output_from_history(history)
                error = error_from_history(history)
                if error:
                    return self.send_json(200, {"status": "error", "error": error})
                return self.send_json(200, {"status": "complete", "result": result} if result else {"status": "working"})
            except Exception as exc:
                return self.send_json(502, {"error": f"Could not check generation: {exc}"})
        if parsed.path == "/api/media":
            try:
                request = urllib.request.urlopen(f"{COMFY_URL}/api/view?{parsed.query}", timeout=30)
                data = request.read()
                self.send_response(200)
                self.send_header("Content-Type", request.headers.get_content_type())
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "private, max-age=3600")
                self.end_headers()
                return self.wfile.write(data)
            except Exception as exc:
                return self.send_json(502, {"error": str(exc)})
        self.send_error(404)

    def send_file(self, path: Path, content_type: str | None = None) -> None:
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", content_type or mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        if self.path != "/api/generate":
            return self.send_error(404)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 2 or length > MAX_BODY:
                raise ValueError("Invalid request size")
            data = json.loads(self.rfile.read(length))
            kind = data.get("kind")
            if kind not in BUILDERS:
                raise ValueError("Choose image, video, or music")
            if not str(data.get("prompt", "")).strip():
                raise ValueError("Describe what you want to create")
            unload_ollama_models()
            if kind == "video" and data.get("long_video"):
                job_id = str(uuid.uuid4())
                set_job(job_id, status="working", progress=0, total=0, message="Preparing long video")
                threading.Thread(target=run_long_video, args=(job_id, data), daemon=True).start()
                return self.send_json(202, {"prompt_id": job_id, "kind": kind})
            response = comfy("/api/prompt", {"prompt": BUILDERS[kind](data)})
            return self.send_json(202, {"prompt_id": response["prompt_id"], "kind": kind})
        except (ValueError, json.JSONDecodeError) as exc:
            return self.send_json(400, {"error": str(exc)})
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:1500]
            return self.send_json(502, {"error": f"ComfyUI rejected the job: {detail}"})
        except Exception as exc:
            return self.send_json(502, {"error": f"Could not start generation: {exc}"})


if __name__ == "__main__":
    print(f"Freyja Creative Studio listening on http://{HOST}:{PORT} (ComfyUI: {COMFY_URL})")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
