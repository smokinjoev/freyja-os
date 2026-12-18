"""Offline regression coverage for both consolidated streaming call contracts."""
import asyncio
import json

import pytest

from freyja.main import _openai_chat_stream


RESPONSE = {
    "id": "chatcmpl-local",
    "created": 123,
    "model": "local-model",
    "choices": [{"message": {"content": "Local answer"}}],
}


def decode(frame):
    assert frame.startswith("data: ") and frame.endswith("\n\n")
    return json.loads(frame[6:])


async def collect(stream):
    return [frame async for frame in stream.body_iterator]


def assert_completion(frames):
    assert frames[-1] == "data: [DONE]\n\n"
    chunks = [decode(frame) for frame in frames[:-1] if "choices" in decode(frame)]
    assert len(chunks) == 3
    for chunk in chunks:
        assert (chunk["id"], chunk["created"], chunk["model"]) == ("chatcmpl-local", 123, "local-model")
        assert chunk["object"] == "chat.completion.chunk"
    assert chunks[0]["choices"][0]["delta"] == {"role": "assistant"}
    assert chunks[1]["choices"][0]["delta"] == {"content": "Local answer"}
    assert chunks[2]["choices"][0] == {"index": 0, "delta": {}, "finish_reason": "stop"}


@pytest.mark.asyncio
async def test_dict_preserves_original_completion_frames():
    stream = _openai_chat_stream(RESPONSE)
    assert stream.media_type == "text/event-stream"
    frames = await collect(stream)
    assert len(frames) == 4
    assert_completion(frames)


@pytest.mark.asyncio
@pytest.mark.parametrize("with_queue", [False, True])
@pytest.mark.parametrize("already_done", [False, True])
async def test_task_finishes_promptly_with_or_without_progress(with_queue, already_done):
    async def run():
        await asyncio.sleep(0)
        return RESPONSE

    task = asyncio.create_task(run())
    if already_done:
        await task
    queue = asyncio.Queue() if with_queue else None
    stream = _openai_chat_stream(task, progress_queue=queue)
    frames = await asyncio.wait_for(collect(stream), timeout=1)
    assert_completion(frames)
    statuses = [decode(frame)["event"]["data"] for frame in frames[:-1] if "event" in decode(frame)]
    assert statuses[0]["done"] is False
    assert statuses[-1]["done"] is True


@pytest.mark.asyncio
async def test_progress_is_emitted_before_agent_finishes():
    finish = asyncio.Event()
    queue = asyncio.Queue()

    async def run():
        await queue.put("Running local tool")
        await finish.wait()
        return RESPONSE

    task = asyncio.create_task(run())
    stream = _openai_chat_stream(task, progress_queue=queue)
    iterator = stream.body_iterator
    await anext(iterator)
    progress = decode(await asyncio.wait_for(anext(iterator), timeout=1))
    assert progress["event"]["data"] == {"description": "Running local tool", "done": False}
    assert not task.done()
    finish.set()
    assert_completion(await asyncio.wait_for(collect(stream), timeout=1))


@pytest.mark.asyncio
async def test_closing_stream_cancels_agent():
    task = asyncio.create_task(asyncio.Event().wait())
    iterator = _openai_chat_stream(task).body_iterator
    await anext(iterator)
    await iterator.aclose()
    assert task.cancelled()


@pytest.mark.asyncio
async def test_disconnect_cleans_up_agent_and_queue_reader():
    reading = asyncio.Event()
    cleaned = asyncio.Event()

    class BlockingQueue(asyncio.Queue):
        async def get(self):
            reading.set()
            try:
                return await super().get()
            finally:
                cleaned.set()

    task = asyncio.create_task(asyncio.Event().wait())
    iterator = _openai_chat_stream(task, progress_queue=BlockingQueue()).body_iterator
    await anext(iterator)
    next_frame = asyncio.create_task(anext(iterator))
    await asyncio.wait_for(reading.wait(), timeout=1)
    next_frame.cancel()
    with pytest.raises(asyncio.CancelledError):
        await next_frame
    assert task.cancelled()
    assert cleaned.is_set()


@pytest.mark.asyncio
async def test_agent_error_propagates_without_success_completion():
    async def run():
        await asyncio.sleep(0)
        raise RuntimeError("local failure")

    task = asyncio.create_task(run())
    iterator = _openai_chat_stream(task, progress_queue=asyncio.Queue()).body_iterator
    await anext(iterator)
    with pytest.raises(RuntimeError, match="local failure"):
        await asyncio.wait_for(anext(iterator), timeout=1)
