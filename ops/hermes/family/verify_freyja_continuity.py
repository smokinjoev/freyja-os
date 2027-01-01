"""Run inside OpenWebUI: synthetic long transcript + native memory probe.

Writes private results to the data backup directory, never credentials.
Exercises the actual frontend completion route and the production compaction threshold.
"""
import json
import os
from pathlib import Path
import random
import time
import urllib.request
import uuid
import jwt

owner = os.environ.get('OPENWEBUI_USER_ID', '').strip()
if not owner:
    raise SystemExit('OPENWEBUI_USER_ID is required; no changes made.')

os.umask(0o077)

OUTPUT = Path('/app/backend/data/backups/hermes-family-migration')
marker = 'freyja-acceptance-' + uuid.uuid4().hex[:12]
token = jwt.encode({'id': owner,
                    'exp': int(time.time()) + 7200},
                   os.environ['WEBUI_SECRET_KEY'], algorithm='HS256')

def request(messages, name):
    start = time.time()
    req = urllib.request.Request('http://127.0.0.1:8080/api/chat/completions',
        data=json.dumps({'model': 'freyja', 'stream': False, 'messages': messages}).encode(),
        headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=1800) as response:
            data = json.load(response)
        row = {'check': name, 'seconds': round(time.time()-start, 1),
               'answer': data.get('choices', [{}])[0].get('message', {}).get('content', ''),
               'usage': data.get('usage', {})}
    except Exception as error:
        row = {'check': name, 'error': str(error), 'seconds': round(time.time()-start, 1)}
    (OUTPUT / ('freyja-' + name + '.json')).write_text(json.dumps(row, indent=2))
    print(json.dumps(row), flush=True)
    return row

request([{'role': 'user', 'content':
    'Memory acceptance test ' + marker + '. Use your native persistent memory tool to '
    'save this exact temporary entry: "Synthetic acceptance marker: ' + marker +
    '; test only, not a family preference." Do not merely acknowledge it. '
    'Do not modify any other memory entries. Report whether the tool succeeded.'}], 'memory-write')
(OUTPUT / 'freyja-memory-marker.json').write_text(json.dumps({'marker': marker}))

# Synthetic routine records are deliberately not household facts or instructions.
# Distinct words avoid pathological compression of one repeated string.
rng = random.Random(1741)
words = ['amber', 'cedar', 'orchard', 'meadow', 'harbor', 'violet', 'river',
         'copper', 'garden', 'silver', 'willow', 'granite', 'cloud', 'maple',
         'sunrise', 'forest', 'island', 'ocean', 'valley', 'field']
first = 'Synthetic long-conversation acceptance test ' + marker + '. These records are fictional.'
messages = [{'role': 'user', 'content': first},
            {'role': 'assistant', 'content': 'Understood; these are fictional test records.'}]
for i in range(24):
    text = ' '.join(rng.choice(words) for _ in range(1400))
    if i == 7:
        text = ('Critical fictional project facts to retain: project is Lantern Orchard; '
                'meeting day is Thursday; recovery code is COBALT-719. ' + text)
    messages.extend([{'role': 'user', 'content': 'Routine fictional record %d: %s' % (i, text)},
                     {'role': 'assistant', 'content': 'Record %d received.' % i}])
messages.append({'role': 'user', 'content':
    'Return the fictional project name, meeting day and recovery code from earlier. '
    'Then use a terminal tool to write and run a temporary Python script under /workspace '
    'that calculates 19 * 23, asserts the result is 437, and prints the result. '
    'Report whether that script actually passed. Do not change any existing project files. '
    'Do not save these fictional records in persistent personal memory.'})
(OUTPUT / 'freyja-long-context-input.json').write_text(json.dumps({
    'marker': marker, 'first_user': first, 'characters': sum(len(m['content']) for m in messages),
    'messages': len(messages), 'synthetic': True}))
result = request(messages, 'long-context')
if result.get('answer'):
    # Save a reviewable frontend conversation using its native API, not a DB edit.
    history = {}
    previous = None
    for message in messages + [{'role': 'assistant', 'content': result['answer']}]:
        mid = str(uuid.uuid4())
        history[mid] = dict(message, id=mid, parentId=previous, childrenIds=[],
                            timestamp=int(time.time()))
        if message['role'] == 'assistant':
            history[mid].update(model='freyja', done=True)
        if previous:
            history[previous]['childrenIds'].append(mid)
        previous = mid
    chat = {'title': '[Acceptance] Freyja long-context (synthetic)', 'models': ['freyja'],
            'history': {'messages': history, 'currentId': previous},
            'messages': list(history.values()), 'timestamp': int(time.time()*1000)}
    req = urllib.request.Request('http://127.0.0.1:8080/api/v1/chats/new',
        data=json.dumps({'chat': chat}).encode(),
        headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=60) as response:
        saved = json.load(response)
    result['openweb_chat_id'] = saved['id']
    (OUTPUT / 'freyja-long-context.json').write_text(json.dumps(result, indent=2))
    print('SAVED_LONG_CONTEXT_CHAT', saved['id'], flush=True)
