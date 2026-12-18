"""Populate missing native titles for already-imported historical sessions.

Uses Hermes's native title API; never reimports or rewrites message contents.
"""
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, '/home/joe/.hermes/hermes-agent')
from hermes_state import SessionDB

root = Path('/home/joe/hermes-family')
for profile in json.loads((root / 'agents.private.json').read_text()):
    path = Path(profile['home']) / 'state.db'
    with sqlite3.connect('file:' + str(path) + '?mode=ro', uri=True) as connection:
        rows = connection.execute(
            "SELECT id,display_name,origin_json FROM sessions "
            "WHERE source='legacy' AND title IS NULL").fetchall()
    with SessionDB(db_path=path) as database:
        for sid, display, origin in rows:
            metadata = json.loads(origin or '{}')
            title = '[%s] %s · %s' % (metadata.get('legacy_source', 'legacy'),
                (display or 'Historical conversation')[:60],
                sid[-12:])
            database.set_session_title(sid, title)
    print(json.dumps({'profile': profile['slug'], 'titles_repaired': len(rows)}))
