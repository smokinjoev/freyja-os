"""OpenWebUI SSE adaptation for the existing Hermes API; no proxy service.

Custom Hermes lifecycle frames become native OpenWebUI status events. A stable
admission identity lets Stop cancel canonical work instead of detaching a viewer.
"""
import asyncio
import hashlib
import json
import logging
import re
import time
from urllib.parse import urlsplit, urlunsplit, quote
import uuid

import aiohttp

log = logging.getLogger(__name__)

def is_hermes(url):
    parsed = urlsplit(str(url))
    return parsed.hostname == '100.119.235.114' and parsed.port == 8650

def request_headers(url, headers, metadata=None):
    if not is_hermes(url):
        return headers
    headers = dict(headers)
    identity = str(metadata.setdefault('_hermes_request_key', uuid.uuid4().hex)
                   if isinstance(metadata, dict) else uuid.uuid4().hex)
    if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,200}', identity):
        identity = uuid.uuid4().hex
    headers.setdefault('Idempotency-Key', 'owui-' + identity)
    return headers

def control(response):
    url = urlsplit(str(response.url))
    headers = response.request_info.headers
    key = headers.get('Idempotency-Key')
    auth = headers.get('Authorization', '')
    if not key or not auth.startswith('Bearer '):
        return None
    parts = url.path.split('/')
    profile = parts[2] if len(parts) > 2 and parts[1] == 'p' else 'default'
    scope = hashlib.sha256((profile + '\0' + auth[7:]).encode()).hexdigest()
    run_id = 'chat:' + scope + ':' + key
    base = url.path.rsplit('/chat/completions', 1)[0] + '/runs/' + quote(run_id, safe='')
    return urlunsplit((url.scheme, url.netloc, base, '', '')), {'Authorization': auth}

def status(description, done=False):
    return ('data: ' + json.dumps({'event': {'type': 'status', 'data': {
        'description': description, 'done': done}}}) + '\n\n').encode()

def tool_label(name):
    lower = name.lower()
    if 'search' in lower and 'tool_search' not in lower: return 'Searching'
    if name == 'tool_search': return 'Finding the right tool'
    if name in {'tool_describe', 'skill_view'}: return 'Checking tool instructions'
    if name == 'terminal': return 'Running a command'
    if name in {'read_file', 'search_files'}: return 'Reading files'
    if 'home' in lower: return 'Using Home Assistant'
    if 'calendar' in lower: return 'Checking the calendar'
    if 'email' in lower: return 'Using email tools'
    return 'Using a tool'

async def stop_run(target):
    if not target:
        return False
    url, headers = target
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as client:
        for attempt in range(4):
            async with client.post(url + '/stop', headers=headers, json={}) as response:
                if response.status == 200:
                    log.info('Hermes backend stop accepted')
                    return True
                if response.status != 404:
                    log.warning('Hermes backend stop rejected: HTTP %s', response.status)
                    return False
            await asyncio.sleep(0.2 * (attempt + 1))
    log.warning('Hermes backend admission was not found for cancellation')
    return False

async def waiting_stage(target, stage):
    if not target:
        return stage
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=2)) as client:
            async with client.get(target[0], headers=target[1]) as response:
                if response.status != 200:
                    return stage
                state = (await response.json()).get('status')
        if state == 'queued':
            return 'Queued behind an earlier request'
        if state == 'waiting_for_approval':
            return 'Approval required — Stop, then request this action in Smith’s terminal'
        if state == 'running' and stage.startswith(('Queued', 'Starting')):
            return 'Waiting for the model'
    except Exception:
        pass
    return stage

async def stream(response):
    target = control(response)
    started = time.monotonic()
    stage = 'Queued or waiting for the model'
    ended = False
    event = ''
    lines = []
    pending = None
    last_feedback = 0.0
    try:
        yield status('Starting request')
        while True:
            if pending is None:
                pending = asyncio.create_task(response.content.readline())
            ready, _ = await asyncio.wait({pending}, timeout=1)
            elapsed = time.monotonic() - started
            if not ready:
                if elapsed - last_feedback >= 10:
                    last_feedback = elapsed
                    stage = await waiting_stage(target, stage)
                    yield status(f'{stage} · {int(elapsed)}s elapsed')
                continue
            raw = pending.result()
            pending = None
            if not raw:
                break
            line = raw.decode('utf-8', 'replace').rstrip('\r\n')
            if line.startswith('event:'):
                event = line[6:].strip()
            elif line.startswith('data:'):
                lines.append(line[5:].lstrip())
            elif line == '' and lines:
                text = '\n'.join(lines)
                lines = []
                if text == '[DONE]':
                    ended = True
                    yield status('Finished', True)
                    yield b'data: [DONE]\n\n'
                    break
                try:
                    data = json.loads(text)
                except ValueError:
                    event = ''
                    continue
                if isinstance(data.get('usage'), dict):
                    # Agent billing sums several model calls; it is not one context size.
                    data['usage']['hermes_aggregate'] = True
                    text = json.dumps(data, ensure_ascii=False)
                if event == 'hermes.tool.progress':
                    stage = tool_label(data.get('tool', '')) if data.get('status') == 'running' else 'Preparing the next step'
                    yield status(f'{stage} · {int(elapsed)}s elapsed')
                elif event == 'hermes.status':
                    stage = 'Waiting for the model' if 'wait' in str(data.get('kind', '')).lower() else 'Processing request'
                    yield status(f'{stage} · {int(elapsed)}s elapsed')
                elif event == 'approval.request':
                    stage = 'Approval required — Stop, then request this action in Smith’s terminal'
                    yield status(stage)
                else:
                    delta = (data.get('choices') or [{}])[0].get('delta', {})
                    if delta.get('content') or delta.get('reasoning_content'):
                        if stage != 'Generating the response':
                            stage = 'Generating the response'
                            yield status(f'{stage} · {int(elapsed)}s elapsed')
                    yield ('data: ' + text + '\n\n').encode()
                event = ''
    finally:
        if pending is not None:
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)
        if not ended:
            try:
                await asyncio.shield(stop_run(target))
            except (Exception, asyncio.CancelledError):
                log.warning('Hermes cancellation could not be confirmed')
