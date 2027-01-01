from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, HttpUrl


class RoadChatRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=8000)
    conversation_id: str | None = Field(default=None, max_length=128)


class PairDeviceRequest(BaseModel):
    code: str = Field(min_length=8, max_length=32)
    device_name: str = Field(default="Road Mode phone", min_length=1, max_length=100)


class PlaybackUpdate(BaseModel):
    item_id: str = Field(min_length=1, max_length=200)
    source: Literal["librivox", "gutenberg", "iris"]
    title: str = Field(min_length=1, max_length=500)
    chapter: int = Field(default=0, ge=0)
    position_seconds: float = Field(default=0, ge=0)
    duration_seconds: float | None = Field(default=None, ge=0)


class PlaybackState(PlaybackUpdate):
    updated_at: datetime


class BatchJobCreate(BaseModel):
    kind: Literal["prepare_book", "translate", "narrate"]
    source: Literal["gutenberg", "librivox", "iris"]
    source_url: HttpUrl
    title: str = Field(min_length=1, max_length=500)
    source_language: str = Field(default="en", min_length=2, max_length=35)
    target_language: str | None = Field(default=None, min_length=2, max_length=35)


class BatchJob(BaseModel):
    job_id: str
    kind: str
    source: str
    source_url: str
    title: str
    source_language: str
    target_language: str | None
    status: Literal["queued", "running", "paused", "complete", "failed"]
    checkpoint_chapter: int
    created_at: datetime
    updated_at: datetime
