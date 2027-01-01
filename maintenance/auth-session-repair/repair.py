"""Repair the persisted Open WebUI return URL and 30-day browser session duration."""
import datetime
import json
from pathlib import Path
import urllib.request

url = 'http://127.0.0.1:3001/api/v1/auths/admin/config'
key = (Path.home() / '.freyja/open-webui-api-key').read_text().strip()
def call(payload=None):
    req = urllib.request.Request(url, headers={'Authorization':'Bearer '+key, 'Content-Type':'application/json'},
        data=None if payload is None else json.dumps(payload).encode())
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.load(response)
old = call()
changes = {'WEBUI_URL':'https://atlas.tail3995b4.ts.net', 'BROWSER_SESSION_MAX_AGE':'30d'}
stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
backup = Path.home() / 'freyja-os/backups' / ('openwebui-auth-session-' + stamp + '.json')
backup.parent.mkdir(parents=True, exist_ok=True)
with open(backup, 'x', opener=lambda path, flags: __import__('os').open(path, flags, 0o600)) as f:
    json.dump(old, f, indent=2)
# Leave MFA policy out: it is unchanged and requires a separate human session.
payload = {k:v for k,v in old.items() if k not in {'ENABLE_MFA', 'MFA_ALLOW_OAUTH_BYPASS', 'MFA_ALLOW_TRUSTED_HEADER_BYPASS'}}
call({**payload, **changes})
new = call()
assert all(new[k] == v for k,v in changes.items())
assert all(new.get(k) == v for k,v in old.items() if k not in changes), 'Unexpected other config change'
print('Updated:', json.dumps({k:new[k] for k in changes}))
print('Backup:', backup)
