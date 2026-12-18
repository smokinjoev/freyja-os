"""Use the configured account’s real OpenWebUI chat/task/status endpoints; run in its container."""
import json
import os
from pathlib import Path
import time
import urllib.request
import uuid
import jwt

owner = os.environ.get('OPENWEBUI_USER_ID', '').strip()
if not owner:
    raise SystemExit('OPENWEBUI_USER_ID is required; no changes made.')

os.umask(0o077)
token = jwt.encode({'id': owner, 'exp': int(time.time())+600}, os.environ['WEBUI_SECRET_KEY'], algorithm='HS256')
headers = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'}
def call(path, data=None):
    req = urllib.request.Request('http://127.0.0.1:8080'+path,
        data=None if data is None else json.dumps(data).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=40) as response:
        return json.load(response)

user_id, assistant_id = str(uuid.uuid4()), str(uuid.uuid4())
prompt = ('Progress/cancellation acceptance probe ' + uuid.uuid4().hex +
          '. Do not use tools. Write a detailed 2000-word explanation of how rain forms.')
user = {'id': user_id, 'role': 'user', 'content': prompt, 'parentId': None,
        'childrenIds': [assistant_id], 'models': ['cloyd'], 'timestamp': int(time.time())}
assistant = {'id': assistant_id, 'role': 'assistant', 'content': '', 'parentId': user_id,
             'childrenIds': [], 'model': 'cloyd', 'modelIdx': 0, 'done': False,
             'timestamp': int(time.time())}
chat = call('/api/v1/chats/new', {'chat': {
    'title': '[Acceptance] Hermes progress and Stop', 'models': ['cloyd'],
    'history': {'messages': {user_id: user, assistant_id: assistant}, 'currentId': assistant_id},
    'messages': [user, assistant]}})
chat_id = chat['id']
report = {'chat_id': chat_id, 'assistant_id': assistant_id, 'prompt': prompt}
try:
    task = call('/api/chat/completions', {'model': 'cloyd', 'stream': True,
        'messages': [{'role': 'user', 'content': prompt}], 'chat_id': chat_id,
        'id': assistant_id, 'user_message': user, 'session_id': 'hermes-feedback-acceptance'})
    report['task'] = task
    print('PROBE_STARTED', json.dumps({'chat_id': chat_id, 'task': task}), flush=True)
    for i in range(20):
        current = call('/api/v1/chats/'+chat_id)
        message = current['chat']['history']['messages'][assistant_id]
        history = message.get('statusHistory', [])
        if any('elapsed' in status.get('description', '') for status in history):
            break
        time.sleep(1)
    report['progress'] = [status.get('description') for status in history]
finally:
    report['stop_response'] = call('/api/tasks/chat/'+chat_id+'/stop', {})
    report['stopped_at'] = time.time()
    report['remaining_openweb_tasks'] = call('/api/tasks/chat/'+chat_id)
    Path('/app/backend/data/backups/hermes-family-migration/progress-stop-probe.json').write_text(json.dumps(report, indent=2))
    print('PROBE_RESULT', json.dumps(report), flush=True)
