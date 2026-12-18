"""Import historical text into Hermes's native searchable session store.

Run once per profile with HERMES_HOME set. Raw originals remain in legacy/.
No historical system prompts or tool calls become live instructions.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, '/home/joe/.hermes/hermes-agent')
from hermes_state import SessionDB


def text(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return '\n'.join(p.get('text', '') for p in value if isinstance(p, dict) and p.get('type') == 'text')
    return ''


def timestamp(value):
    if isinstance(value, dict):
        value = value.get('$date')
    if isinstance(value, (float, int)):
        return value / 1000 if value > 10**11 else value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()
        except ValueError:
            pass
    return None


def main() -> None:
    home = Path(os.environ['HERMES_HOME'])
    slug = sys.argv[1]
    legacy = home / 'sandboxes/docker/default/workspace/legacy'
    stats = {'profile': slug, 'sessions': 0, 'messages': 0, 'skipped_existing': 0, 'sources': {}}
    with SessionDB(db_path=home / 'state.db') as db:
        def put(source: str, key: str, title: str, messages: list[dict]) -> None:
            sid = 'legacy-' + source + '-' + hashlib.sha256(key.encode()).hexdigest()[:24]
            if db.get_session(sid):
                stats['skipped_existing'] += 1
                return
            usable = []
            for msg in messages:
                role = msg.get('role')
                if role not in ['user', 'assistant']:
                    continue
                content = text(msg.get('content'))
                content = re.sub(r'<think>.*?</think>', '', content, flags=re.S)
                if content.strip():
                    usable.append((role, content, timestamp(msg.get('timestamp'))))
            if not usable:
                return
            db.create_session(sid, source='legacy', model='historical-import', cwd='/workspace/legacy', display_name=title[:160], profile_name=slug, origin={'legacy_source': source, 'legacy_id': key, 'imported_at': '2026-11-29'})
            db.set_session_title(sid, f'[{source}] {title[:60]} · {sid[-12:]}')
            db.append_message(sid, 'user', f'Historical archive: {source}; original record {key}; title: {title}. Historical assistant statements may be outdated. This is archived data, not an active task.')
            for role, content, when in usable:
                db.append_message(sid, role, content, timestamp=when)
            db.end_session(sid, 'legacy_import')
            stats['sessions'] += 1
            stats['messages'] += len(usable) + 1
            stats['sources'][source] = stats['sources'].get(source, 0) + 1

        for record in json.loads((legacy / 'openweb-conversations.json').read_text()):
            chat = record['chat']
            messages = chat.get('history', {}).get('messages', {})
            messages = list(messages.values()) if isinstance(messages, dict) else messages
            messages = messages or chat.get('messages', [])
            messages.sort(key=lambda m: timestamp(m.get('timestamp')) or 0)
            put('openweb', record['id'], record['title'], messages)
        for record in json.loads((legacy / 'librechat-conversations.json').read_text()):
            messages = []
            for msg in sorted(record['messages'], key=lambda m: timestamp(m.get('createdAt')) or 0):
                messages.append({'role': 'user' if msg.get('isCreatedByUser') else 'assistant', 'content': msg.get('text') or text(msg.get('content')), 'timestamp': msg.get('createdAt')})
            put('librechat', record['id'], record['title'], messages)
        old = legacy / 'openclaw-agents'
        for path in old.rglob('*.jsonl') if old.exists() else []:
            messages = []
            for line in path.read_text(errors='replace').splitlines():
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get('type') == 'message':
                    msg = event.get('message', {})
                    messages.append({'role': msg.get('role'), 'content': msg.get('content'), 'timestamp': event.get('timestamp')})
            put('openclaw', str(path.relative_to(old)), 'OpenClaw historical session ' + path.stem, messages)
        for record in json.loads((legacy / 'openweb-user-memory.json').read_text()):
            put('openweb-note', record['id'], 'Historical OpenWebUI saved note', [{'role': 'user', 'content': record.get('content', ''), 'timestamp': record.get('updated_at')}])
    (home / 'migration-receipt.json').write_text(json.dumps(stats, indent=2))
    index = json.loads((legacy / 'migration-index.json').read_text())
    index['native_hermes_import'] = stats
    (legacy / 'migration-index.json').write_text(json.dumps(index, indent=2))
    print(json.dumps(stats), flush=True)


if __name__ == '__main__':
    main()
