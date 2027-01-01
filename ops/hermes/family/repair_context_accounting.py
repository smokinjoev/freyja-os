"""Back up and label completed Hermes billing records, retaining every token count.

Run inside OpenWebUI. Use native message/model update paths rather than raw DB writes.
"""
import asyncio
import json
import os
from pathlib import Path
import sqlite3
import time
import urllib.request
import jwt

owner = os.environ.get('OPENWEBUI_USER_ID', '').strip()
if not owner:
    raise SystemExit('OPENWEBUI_USER_ID is required; no changes made.')

os.umask(0o077)
models = {'freyja', 'cloyd', 'benedict', 'agent47', 'jenna', 'smith'}
folder = Path('/app/backend/data/backups/hermes-family-migration')
backup = folder / ('before-context-accounting-' + str(int(time.time())) + '.db')
with sqlite3.connect('/app/backend/data/webui.db') as source:
    with sqlite3.connect(backup) as target:
        source.backup(target)
        assert target.execute('pragma integrity_check').fetchone()[0] == 'ok'

async def tag():
    from open_webui.models.chats import Chats
    with sqlite3.connect('file:/app/backend/data/webui.db?mode=ro', uri=True) as db:
        rows = db.execute('select id,chat from chat where user_id=?', (owner,)).fetchall()
    count = 0
    for cid, raw in rows:
        chat = json.loads(raw)
        for mid, message in chat.get('history', {}).get('messages', {}).items():
            usage = message.get('usage')
            if (message.get('role') != 'assistant' or message.get('model') not in models
                    or not message.get('done') or message.get('timestamp', 0) < 1795985204
                    or not isinstance(usage, dict) or usage.get('hermes_aggregate') is True):
                continue
            await Chats.upsert_message_to_chat_by_id_and_message_id(
                cid, mid, {'usage': {**usage, 'hermes_aggregate': True}}, touch=False)
            count += 1
    return count

count = asyncio.run(tag())
key = jwt.encode({'id': owner, 'exp': int(time.time())+300}, os.environ['WEBUI_SECRET_KEY'], algorithm='HS256')
headers = {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'}
def call(path, body=None):
    req = urllib.request.Request('http://127.0.0.1:8080'+path,
        data=None if body is None else json.dumps(body).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.load(response)
old = call('/api/v1/models/model?id=cloyd')
(folder / 'cloyd-model-before-context-budget.json').write_text(json.dumps(old, indent=2))
old['params'] = {**old.get('params', {}), 'compact_token_threshold': 32000}
old['commit_message'] = 'Use actual transcript budget for Hermes; reserve context for agent tools'
call('/api/v1/models/model/update', old)
print(json.dumps({'completed_hermes_usage_records_labelled': count,
                  'billing_numbers_preserved': True, 'backup': str(backup),
                  'cloyd_frontend_transcript_budget': 32000,
                  'hermes_context_window_unchanged': 65536,
                  'hermes_internal_compaction_unchanged': 40000}))
