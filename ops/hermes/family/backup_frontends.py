"""On-demand private backup of the current working frontends on Atlas.

No stop, upgrade, scheduling, upload or deletion. Run as joe.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile

os.umask(0o077)
root = Path('/home/joe/hermes-family/backups')
stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
destination = root / ('frontends-' + stamp)
destination.mkdir(mode=0o700)
web = 'freyja-open-webui-atlas-open-webui-1'
dbcopy = '/app/backend/data/backups/hermes-family-migration/current-' + stamp + '.db'
code = '''import sqlite3,sys
with sqlite3.connect('/app/backend/data/webui.db',timeout=60) as source:
 with sqlite3.connect(sys.argv[1],timeout=60) as target:
  source.backup(target,pages=256,sleep=0.1)
  assert target.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
'''
subprocess.run(['docker', 'exec', web, 'python', '-c', code, dbcopy], check=True)
subprocess.run(['docker', 'cp', web + ':' + dbcopy, str(destination / 'openweb.db')], check=True)
with (destination / 'librechat-mongodb.archive.gz').open('wb') as output:
    subprocess.run(['docker', 'exec', 'chat-mongodb', 'mongodump', '--db', 'LibreChat',
                    '--archive', '--gzip', '--quiet'], stdout=output,
                   stderr=subprocess.DEVNULL, check=True)
with (destination / 'librechat-mongodb.archive.gz').open('rb') as archive:
    subprocess.run(['docker', 'exec', '-i', 'chat-mongodb', 'mongorestore',
                    '--archive', '--gzip', '--dryRun', '--quiet'], stdin=archive,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
with (destination / 'openweb-uploads-vector.tar.gz').open('wb') as output:
    subprocess.run(['docker', 'exec', web, 'tar', '-C', '/app/backend/data',
                    '-czf', '-', 'uploads', 'vector_db'], stdout=output,
                   stderr=subprocess.DEVNULL, check=True)

paths = [
    Path('/home/joe/librechat/librechat.yaml'), Path('/home/joe/librechat/.env'),
    Path('/home/joe/librechat/docker-compose.yml'),
    Path('/home/joe/librechat/docker-compose.override.yml'),
    Path('/home/joe/librechat/docker-compose.override.yaml'),
    Path('/home/joe/librechat/deploy-compose.yml'),
    Path('/home/joe/librechat/uploads'), Path('/home/joe/librechat/images'),
    Path('/home/joe/freyja-os/deploy/compose/open-webui'),
    Path('/home/joe/hermes-family/openweb-feedback'),
]
with tarfile.open(destination / 'configuration-and-media.tar.gz', 'w:gz') as archive:
    for path in paths:
        if path.exists():
            archive.add(path, arcname=str(path.relative_to('/home/joe')))
images = {}
for name in [web, 'LibreChat', 'chat-mongodb']:
    images[name] = subprocess.check_output(
        ['docker', 'inspect', name, '--format', '{{.Image}}'], text=True).strip()
(destination / 'manifest.json').write_text(json.dumps({
    'created_utc': stamp, 'images': images,
    'openweb_integrity_check': 'ok', 'mongo_dump_exit': 0, 'mongo_restore_dry_run_exit': 0,
    'consistency': 'Live backup; SQLite online snapshot, Mongo collection dump. No cross-service atomic snapshot.',
    'restore': 'Stop affected frontend before restoration; preserve current data first. Restore SQLite offline; mongorestore the archive to the matching LibreChat DB. Restore config/media and matching images. Preserve secret permissions. Verify Joe account models, chat, and media.'
}, indent=2))
for path in destination.iterdir():
    path.chmod(0o600)
print(json.dumps({'backup': str(destination), 'openweb_integrity': 'ok',
                  'mongo_dump_exit': 0, 'mongo_restore_dry_run_exit': 0,
                  'recorded_images': len(images)}))
