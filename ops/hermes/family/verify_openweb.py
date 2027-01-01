"""Exercise OpenWebUI using the configured account, not an administrator service key."""
import json
import os
from pathlib import Path
import time
import urllib.request

import jwt

owner = os.environ.get('OPENWEBUI_USER_ID', '').strip()
if not owner:
    raise SystemExit('OPENWEBUI_USER_ID is required; no changes made.')

token = jwt.encode({'id': owner, 'exp': int(time.time()) + 3600}, os.environ['WEBUI_SECRET_KEY'], algorithm='HS256')
headers = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'}
results = []
for model in ['freyja', 'cloyd', 'benedict', 'agent47', 'jenna', 'smith']:
    body = {'model': model, 'stream': False, 'messages': [{'role': 'user', 'content': 'Identity check: reply in one short sentence with your own name, your agent framework, and the computer your runtime lives on. Do not use tools.'}]}
    request = urllib.request.Request('http://127.0.0.1:8080/api/chat/completions', data=json.dumps(body).encode(), headers=headers)
    started = time.time()
    try:
        with urllib.request.urlopen(request, timeout=600) as response:
            data = json.load(response)
        answer = data.get('choices', [{}])[0].get('message', {}).get('content', '')
        row = {'model': model, 'seconds': round(time.time() - started, 1), 'answer': answer}
    except Exception as error:
        row = {'model': model, 'error': str(error)}
        if hasattr(error, 'read'):
            row['detail'] = error.read().decode()[:500]
    results.append(row)
    print(json.dumps(row), flush=True)
Path('/app/backend/data/backups/hermes-family-migration/openweb-identity-results.json').write_text(json.dumps(results, indent=2))
