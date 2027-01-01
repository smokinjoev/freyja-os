import hmac
import ipaddress
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, Request

from freyja.config import settings
from freyja.road_mode.models import BatchJobCreate, PairDeviceRequest, PlaybackUpdate, RoadChatRequest
from freyja.road_mode.store import store
from freyja.ollama_client import OllamaClient
from freyja.router import RouteRequest, Router

router = Router()
router.register_clients(OllamaClient(), None)

road_mode_router = APIRouter(prefix="/road-mode", tags=["road-mode"])


def _require_network(request: Request) -> None:
    if not settings.road_mode_enabled:
        raise HTTPException(status_code=404, detail="Road Mode is not enabled.")
    if settings.road_mode_tailscale_only:
        host = request.client.host if request.client else ""
        try:
            address = ipaddress.ip_address(host)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail="Road Mode requires Tailscale or loopback.") from exc
        tailscale = address.version == 4 and address in ipaddress.ip_network("100.64.0.0/10")
        if not address.is_loopback and not tailscale:
            raise HTTPException(status_code=403, detail="Road Mode requires Tailscale or loopback.")


def _require_road_mode(request: Request, authorization: str | None) -> None:
    _require_network(request)
    token_path = Path(settings.road_mode_token_path).expanduser()
    try:
        expected = token_path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise HTTPException(status_code=503, detail="Road Mode credentials are unavailable.") from exc
    supplied = authorization.removeprefix("Bearer ").strip() if authorization else ""
    master_matches = bool(expected) and hmac.compare_digest(supplied, expected)
    if not master_matches and not store.authenticate_device(supplied):
        raise HTTPException(status_code=401, detail="Road Mode authentication failed.")


def _auth(request: Request, authorization: str | None = Header(default=None)) -> None:
    _require_road_mode(request, authorization)


@road_mode_router.post("/pair")
async def pair_device(body: PairDeviceRequest, request: Request) -> dict:
    _require_network(request)
    token = store.exchange_pairing_code(body.code, body.device_name)
    if token is None:
        raise HTTPException(status_code=401, detail="Pairing code is invalid or expired.")
    return {"device_token": token, "expires_in_days": 90}


@road_mode_router.get("/status")
async def status(request: Request, authorization: str | None = Header(default=None)) -> dict:
    _auth(request, authorization)
    return {"status": "ready", "batch_enabled": settings.road_mode_batch_enabled}


@road_mode_router.post("/chat")
async def chat(body: RoadChatRequest, request: Request, authorization: str | None = Header(default=None)) -> dict:
    _auth(request, authorization)
    result = await router.execute(RouteRequest(
        prompt=body.prompt, provider="local", task_type="chat", privacy="private",
        tools_required=False, conversation_id=body.conversation_id,
    ))
    if not result.response:
        raise HTTPException(status_code=503, detail="The local Road Mode copilot is unavailable.")
    return {"response": result.response, "model": result.decision.model, "request_id": result.decision.request_id}


@road_mode_router.put("/playback")
async def save_playback(body: PlaybackUpdate, request: Request, authorization: str | None = Header(default=None)) -> dict:
    _auth(request, authorization)
    return store.save_playback(body).model_dump(mode="json")


@road_mode_router.get("/playback/{item_id}")
async def get_playback(item_id: str, request: Request, authorization: str | None = Header(default=None)) -> dict:
    _auth(request, authorization)
    state = store.get_playback(item_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Playback position not found.")
    return state.model_dump(mode="json")


@road_mode_router.post("/jobs")
async def enqueue_job(body: BatchJobCreate, request: Request, authorization: str | None = Header(default=None)) -> dict:
    _auth(request, authorization)
    try:
        job = store.enqueue(body)
    except ValueError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    return job.model_dump(mode="json")


@road_mode_router.get("/jobs")
async def list_jobs(request: Request, authorization: str | None = Header(default=None), limit: int = 50) -> dict:
    _auth(request, authorization)
    return {"jobs": [job.model_dump(mode="json") for job in store.list_jobs(limit)]}
