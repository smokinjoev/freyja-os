"""Run inside OpenWebUI to register the existing Terminals manager natively."""
import json
import os
from pathlib import Path
import time
import urllib.request
import jwt

owner = os.environ.get('OPENWEBUI_USER_ID', '').strip()
if not owner:
    raise SystemExit('OPENWEBUI_USER_ID is required; no changes made.')

os.umask(0o077)
plan = Path('/tmp/smith-terminal-connection.private.json')
key = json.loads(plan.read_text())['key']
token = jwt.encode({'id': owner, 'exp': int(time.time())+600},
                   os.environ['WEBUI_SECRET_KEY'], algorithm='HS256')
def call(path, body=None):
    req = urllib.request.Request('http://127.0.0.1:8080' + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=120) as response:
        return json.load(response)

old = call('/api/v1/configs/terminal_servers')
backup = Path('/app/backend/data/backups/hermes-family-migration/terminal-config-before-smith.json')
if not backup.exists():
    backup.write_text(json.dumps(old))
connections = old.get('TERMINAL_SERVER_CONNECTIONS') or []
connection = next((c for c in connections if c.get('id') == 'terminals'), None)
if connection is None:
    connection = {'id': 'terminals'}
    connections.append(connection)
connection.update(name='Coding Workspaces', enabled=True, url='http://terminals:3000',
    key=key, auth_type='bearer', server_type='orchestrator')
connection.setdefault('config', {})['access_grants'] = [
    {'principal_type': 'user', 'principal_id': owner, 'permission': permission}
    for permission in ['read', 'write']]
call('/api/v1/configs/terminal_servers', {'TERMINAL_SERVER_CONNECTIONS': connections})
verified = call('/api/v1/configs/terminal_servers/verify', connection)
terminals = call('/api/v1/terminals/')
plan.unlink()
print(json.dumps({'connection_verified': verified,
                  'visible_terminals': [{k: t.get(k) for k in ['id', 'name', 'scope', 'template_id']}
                                        for t in terminals]}))
