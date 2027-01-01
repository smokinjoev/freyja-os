"""Run on Atlas; creates the push function without changing existing functions."""
import base64
import datetime
import json
from pathlib import Path
import subprocess
import urllib.request

ROOT = Path(__file__).resolve().parent
CONTAINER = 'freyja-open-webui-atlas-open-webui-1'
FID = 'openclaw_web_push'
key = (Path.home() / '.freyja/open-webui-api-key').read_text().strip()
def api(path, payload=None):
    request = urllib.request.Request('http://127.0.0.1:3001/api/v1/functions' + path,
        headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'},
        data=None if payload is None else json.dumps(payload).encode())
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.load(response)

functions = api('/')
if any(f['id'] == FID for f in functions):
    raise SystemExit('Function already exists; refusing to replace it')
stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
backup = Path.home() / 'freyja-os/backups' / ('openwebui-push-' + stamp)
backup.mkdir(parents=True, mode=0o700)
export = backup / 'functions-before.json'
export.touch(mode=0o600)
export.write_text(json.dumps(api('/export'), indent=2))
serve = subprocess.check_output(['tailscale', 'serve', 'status', '--json'], text=True)
(backup / 'tailscale-serve-before.json').write_text(serve)
public_der = subprocess.check_output(['docker', 'exec', CONTAINER, 'openssl', 'ec', '-in',
    '/app/backend/data/web-push/vapid_private.pem', '-pubout', '-outform', 'DER'], stderr=subprocess.DEVNULL)
public = base64.urlsafe_b64encode(public_der[-65:]).decode().rstrip('=')
(ROOT / 'public-config.json').write_text(json.dumps({'VAPID_PUBLIC_KEY':public, 'FUNCTION_ID':FID, 'OFFLINE':'0', 'CHAT_CACHE':'0'}))
created = api('/create', {'id':FID, 'name':'Web Push', 'content':(ROOT / 'upstream/openclaw_web_push.py').read_text(), 'meta':{'description':'Push-only trial; no message previews or offline caching'}})
assert created['type'] == 'event', created['type']
api('/id/' + FID + '/valves/update', {'VAPID_PRIVATE_KEY_FILE':'/app/backend/data/web-push/vapid_private.pem',
    'VAPID_SUBJECT':'https://atlas.tail3995b4.ts.net', 'PREVIEW_CHARS':0, 'CHANNEL_PREVIEW_CHARS':0,
    'NOTIFICATION_ACTIONS':'mute', 'SWIPE_READ':False})
if not created['is_active']:
    api('/id/' + FID + '/toggle', {})
print('Push event function installed and enabled. Backup:', backup)
