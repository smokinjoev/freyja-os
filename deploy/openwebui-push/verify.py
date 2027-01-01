"""Read-only live checks; credentials remain on Atlas."""
import json
from pathlib import Path
import urllib.request
import urllib.error
key = (Path.home() / '.freyja/open-webui-api-key').read_text().strip()
base = 'http://127.0.0.1:3002'
origin = 'https://atlas.tail3995b4.ts.net'
def request(path, headers=None, data=None):
    req = urllib.request.Request(base + path, headers=headers or {}, data=data)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers
assert request('/oc-push-state')[0] == 403
assert request('/oc-push-state', {'Cookie':'token=invalid', 'X-OC-Account':'test', 'Origin':'https://wrong.invalid'}, b'{}')[0] == 403
assert request('/oc-push-state', {'Cookie':'token=invalid', 'X-OC-Account':'test'})[0] == 502
print('Unauthenticated, foreign-origin, and invalid-session requests rejected: PASS')
print('Real browser-cookie enrollment requires device verification')
for path in ['/oc-sw.js', '/static/loader.js']:
    status, body, h = request(path)
    assert status == 200
    assert h['cache-control'] == 'no-cache'
    assert b'__OC_OFFLINE__' not in body and b'__VAPID_PUBLIC_KEY__' not in body
    print(path + ': PASS')
assert json.loads(request('/api/version')[1])['version'] == '0.14.3'
status, body, _ = request('/api/v1/functions/id/openclaw_web_push', {'Authorization':'Bearer ' + key})
function = json.loads(body)
assert status == 200 and function['is_active'] and function['type'] == 'event'
print('Upstream API and active event function: PASS')
