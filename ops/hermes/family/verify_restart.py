"""After continuity test: refuse busy restart, then test native persisted resume.

Run on Atlas. Does not stop frontends or send messages/change devices.
"""
import json
import os
import hashlib
from pathlib import Path
import sqlite3
import subprocess
import time
import urllib.request

os.umask(0o077)
root = Path('/home/joe/hermes-family')
profiles = json.loads((root / 'agents.private.json').read_text())
web = 'freyja-open-webui-atlas-open-webui-1'
prefix = '/app/backend/data/backups/hermes-family-migration/'
def result(name):
    return json.loads(subprocess.check_output(['docker', 'exec', web, 'cat', prefix + name]))

test = result('freyja-long-context-input.json')
answer = result('freyja-long-context.json')
if not all(value.lower() in answer.get('answer', '').lower()
           for value in ['Lantern Orchard', 'Thursday', 'COBALT-719', '437']):
    raise SystemExit('Pre-restart long-context check did not retain all expected facts; inspect before restart.')
for profile in profiles:
    with sqlite3.connect('file:' + str(Path(profile['home']) / 'state.db') + '?mode=ro', uri=True) as db:
        active = db.execute('SELECT count(*) FROM session_turn_leases WHERE expires_at>?',
                            (time.time(),)).fetchone()[0]
    if active:
        raise SystemExit('Busy profile; restart deferred: ' + profile['slug'])

with sqlite3.connect('file:' + str(root / 'state/state.db') + '?mode=ro', uri=True) as db:
    matches = db.execute('SELECT DISTINCT m.session_id,s.started_at FROM messages m '
                         'JOIN sessions s ON s.id=m.session_id WHERE m.content=? ORDER BY s.started_at',
                         (test['first_user'],)).fetchall()
    if matches:
        session_id = matches[0][0]
    else:
        # This test sends no system message. OpenWebUI-style sessions use the stock
        # fingerprint of system + newline + first user; supplied history may not be
        # copied verbatim into the native database before compaction.
        session_id = 'api-' + hashlib.sha256(('\n' + test['first_user']).encode()).hexdigest()[:16]
        if not db.execute('SELECT id FROM sessions WHERE id=?', (session_id,)).fetchone():
            raise SystemExit('Could not identify persisted long-context session; no restart performed.')
    lineage = db.execute('WITH RECURSIVE tree(id) AS (SELECT ? UNION ALL '
                         'SELECT s.id FROM sessions s JOIN tree t ON s.parent_session_id=t.id) '
                         'SELECT s.id,s.parent_session_id,s.end_reason FROM sessions s '
                         'JOIN tree t ON s.id=t.id', (session_id,)).fetchall()
    ids = [row[0] for row in lineage]
    summaries = sum(db.execute('SELECT count(*) FROM messages WHERE session_id=? '
                               'AND _compressed_summary=1', (sid,)).fetchone()[0] for sid in ids)
if summaries == 0:
    raise SystemExit('No native compressed summary observed; inspect compaction before restart.')

subprocess.run(['systemctl', '--user', 'restart', 'hermes-family'], check=True, timeout=100)
for attempt in range(30):
    try:
        with urllib.request.urlopen('http://100.119.235.114:8650/health', timeout=2) as response:
            if response.status == 200:
                break
    except Exception:
        time.sleep(1)
else:
    raise SystemExit('Gateway failed to become healthy after restart.')

p = next(p for p in profiles if p['slug'] == 'freyja')
prompt = ('Continue our synthetic acceptance conversation using persisted history. '
          'What were the fictional project name, meeting day and recovery code? '
          'Use a terminal tool to calculate 31 * 17 and report the actual result. '
          'Do not search other sessions, read personal memory, browse, or change any device.')
request = urllib.request.Request(p['base_url'] + '/chat/completions',
    data=json.dumps({'model': 'freyja', 'stream': False,
                     'messages': [{'role': 'user', 'content': prompt}]}).encode(),
    headers={'Authorization': 'Bearer ' + p['api_key'], 'Content-Type': 'application/json',
             'X-Hermes-Session-Id': session_id})
started = time.time()
with urllib.request.urlopen(request, timeout=900) as response:
    data = json.load(response)
text = data.get('choices', [{}])[0].get('message', {}).get('content', '')
report = {'gateway_restarted': True, 'session_id': session_id,
          'native_summaries_before_restart': summaries, 'lineage': lineage,
          'seconds': round(time.time()-started, 1), 'answer': text,
          'facts_and_calculation_present': all(x.lower() in text.lower()
              for x in ['Lantern Orchard', 'Thursday', 'COBALT-719', '527'])}
(root / 'restart-acceptance.json').write_text(json.dumps(report, indent=2))
print(json.dumps(report), flush=True)
