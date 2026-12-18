"""On-demand consistent Hermes family backup. Run on Atlas as joe.

No service stop, scheduling, remote upload, or automatic deletion.
Archives contain credentials: keep private.
"""
import json
import os
from pathlib import Path
import sqlite3
import tarfile
from datetime import datetime, timezone

os.umask(0o077)
ROOT = Path('/home/joe/hermes-family')
stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
destination = ROOT / 'backups' / ('hermes-' + stamp)
destination.mkdir(parents=True, mode=0o700)
plans = json.loads((ROOT / 'agents.private.json').read_text())
databases = []
snapshot_files = set()
for plan in plans:
    home = Path(plan['home'])
    for database in list(home.glob('*.db')) + list((home / 'cron').glob('*.db')):
        target = destination / plan['slug'] / database.relative_to(home)
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with sqlite3.connect('file:' + str(database) + '?mode=ro', uri=True, timeout=60) as src:
            with sqlite3.connect(target, timeout=60) as dst:
                src.backup(dst, pages=256, sleep=0.1)
                if dst.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                    raise RuntimeError('Backup integrity failed: ' + str(target))
        databases.append(str(target.relative_to(destination)))
        snapshot_files.update(str(database.relative_to(ROOT)) + suffix
                              for suffix in ['', '-wal', '-shm'])

def exclude(info):
    parts = Path(info.name).parts
    if any(p in {'node_modules', '__pycache__', 'logs', 'cache', 'image_cache',
                 'audio_cache', 'images', 'attachments'} for p in parts):
        return None
    if info.name in snapshot_files or info.name.endswith(('.lock', '.sock', '.pid')):
        return None
    return info

with tarfile.open(destination / 'configuration-memory-workspaces.tar.gz', 'w:gz') as archive:
    for name in ['state', 'shared', 'integrations', 'agents.private.json', 'core-tokens.json']:
        archive.add(ROOT / name, arcname=name, filter=exclude)
    for name in ['hermes-family.service', 'freyja-smith-code-web.service']:
        unit = Path.home() / '.config/systemd/user' / name
        if unit.exists():
            archive.add(unit, arcname='systemd/' + name)
    for command in ['smith', 'smith-code', 'smith-workspace']:
        launcher = Path.home() / '.local/bin' / command
        if launcher.exists():
            archive.add(launcher, arcname='bin/' + command)
    smith_media = Path.home() / '.config/hermes-family-media.json'
    if smith_media.exists():
        archive.add(smith_media, arcname='config/hermes-family-media.json')
    npm_lock = ROOT / 'integrations/node_modules/.package-lock.json'
    if npm_lock.exists():
        archive.add(npm_lock, arcname='dependency-metadata/npm-installed-lock.json')
(destination / 'manifest.json').write_text(json.dumps({
    'created_utc': stamp, 'databases': databases,
    'scope': 'Hermes databases, config, memories, skills, workspace, integrations and launcher',
    'consistency': 'Each SQLite database independently online-backed-up and integrity-checked; files are a live snapshot.',
    'baseline_versions': {'hermes': '0.23.5', 'mcp-searxng': '2.12.0', 'himalaya': '3.0.0', 'managed_node': '26.12.1'},
    'excluded': 'Frontend databases/media, runtime caches, logs, npm dependencies; use frontend backups separately.'
}, indent=2))
print(json.dumps({'backup': str(destination), 'checked_databases': len(databases)}))
