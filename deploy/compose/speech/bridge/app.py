import asyncio
import io
import os
import wave

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from wyoming.asr import Transcribe, Transcript
from wyoming.audio import AudioChunk, AudioStart, AudioStop
from wyoming.client import AsyncTcpClient
from wyoming.tts import Synthesize


app = FastAPI(title="Verant Family Speech Bridge")
API_KEY = os.environ.get("SPEECH_API_KEY", "")
WHISPER_HOST = os.environ.get("WHISPER_HOST", "127.0.0.1")
WHISPER_PORT = int(os.environ.get("WHISPER_PORT", "10300"))
PIPER_HOST = os.environ.get("PIPER_HOST", "127.0.0.1")
PIPER_PORT = int(os.environ.get("PIPER_PORT", "10200"))
PIPER_VOICE_PORTS = {
    "jenny": int(os.environ.get("PIPER_JENNY_PORT", "10200")),
    "alan": int(os.environ.get("PIPER_ALAN_PORT", "10201")),
    "lessac": int(os.environ.get("PIPER_LESSAC_PORT", "10202")),
    "alba": int(os.environ.get("PIPER_ALBA_PORT", "10203")),
}
PIPER_VOICE_ALIASES = {
    "en_gb-jenny_dioco-medium": "jenny",
    "en_gb-alan-medium": "alan",
    "en_us-lessac-medium": "lessac",
    "en_gb-alba-medium": "alba",
    "amy": "jenny",
    "alloy": "jenny",
}


def authorize(authorization: str | None) -> None:
    if API_KEY and authorization != f"Bearer {API_KEY}":
        raise HTTPException(status_code=401, detail="Invalid API key")


async def decode_audio(data: bytes) -> bytes:
    process = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
        "-f", "s16le", "-ac", "1", "-ar", "16000", "pipe:1",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    pcm, error = await process.communicate(data)
    if process.returncode != 0:
        detail = error.decode(errors="replace")[-300:]
        raise HTTPException(status_code=400, detail=f"Audio decode failed: {detail}")
    return pcm


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/audio/voices")
async def voices() -> dict[str, list[dict[str, str]]]:
    return {
        "voices": [
            {"id": "jenny", "name": "Jenny"},
            {"id": "alan", "name": "Alan"},
            {"id": "lessac", "name": "Lessac"},
            {"id": "alba", "name": "Alba"},
        ]
    }


@app.post("/v1/audio/transcriptions")
async def transcribe(
    file: UploadFile = File(...),
    model: str = Form("wyoming-whisper"),
    language: str = Form("en"),
    authorization: str | None = Header(default=None),
) -> dict[str, str]:
    del model
    authorize(authorization)
    pcm = await decode_audio(await file.read())
    client = AsyncTcpClient(WHISPER_HOST, WHISPER_PORT)
    await client.connect()
    try:
        await client.write_event(Transcribe(language=language).event())
        await client.write_event(AudioStart(rate=16000, width=2, channels=1).event())
        for offset in range(0, len(pcm), 32000):
            await client.write_event(
                AudioChunk(rate=16000, width=2, channels=1, audio=pcm[offset : offset + 32000]).event()
            )
        await client.write_event(AudioStop().event())
        while True:
            event = await client.read_event()
            if event is None:
                raise HTTPException(status_code=502, detail="Whisper closed without a transcript")
            if Transcript.is_type(event.type):
                return {"text": Transcript.from_event(event).text}
    finally:
        await client.disconnect()


class SpeechRequest(BaseModel):
    input: str
    model: str | None = None
    voice: str | None = None


@app.post("/v1/audio/speech")
async def speech(
    request: SpeechRequest,
    authorization: str | None = Header(default=None),
) -> Response:
    authorize(authorization)
    requested_voice = (request.voice or "jenny").strip().lower()
    voice = PIPER_VOICE_ALIASES.get(requested_voice, requested_voice)
    port = PIPER_VOICE_PORTS.get(voice, PIPER_PORT)
    last_error = "Piper returned no audio"
    for attempt in range(2):
        client = AsyncTcpClient(PIPER_HOST, port)
        rate, width, channels = 22050, 2, 1
        chunks: list[bytes] = []
        try:
            await client.connect()
            await client.write_event(Synthesize(text=request.input).event())
            while True:
                event = await client.read_event()
                if event is None:
                    break
                if AudioStart.is_type(event.type):
                    audio_start = AudioStart.from_event(event)
                    rate, width, channels = audio_start.rate, audio_start.width, audio_start.channels
                elif AudioChunk.is_type(event.type):
                    chunks.append(AudioChunk.from_event(event).audio)
                elif AudioStop.is_type(event.type):
                    break
            if chunks:
                break
        except Exception as exc:
            last_error = f"Piper request failed: {type(exc).__name__}"
        finally:
            await client.disconnect()
        if attempt == 0:
            await asyncio.sleep(0.15)
    else:
        raise HTTPException(status_code=502, detail=last_error)

    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(width)
        wav.setframerate(rate)
        wav.writeframes(b"".join(chunks))
    return Response(output.getvalue(), media_type="audio/wav", headers={"X-Freyja-Voice": voice})
