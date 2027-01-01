"""Private, on-demand backup of Smith's OpenTerminal configuration and files."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import importlib.util

owner = os.environ.get('OPENWEBUI_USER_ID', '').strip()
if not owner:
    raise SystemExit('OPENWEBUI_USER_ID is required; no changes made.')

os.umask(0o077)
root = Path('/home/joe/hermes-family')
destination = root / 'backups' / ('smith-workspace-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
destination.mkdir(mode=0o700)
manager = 'freyja-open-webui-atlas-terminals-1'
subprocess.run(['docker', 'exec', manager, 'python', '-c',
    "import sqlite3; s=sqlite3.connect('/app/data/terminals.db'); d=sqlite3.connect('/tmp/smith-workspace-backup.db'); s.backup(d); assert d.execute('pragma integrity_check').fetchone()[0]=='ok'; d.close(); s.close()"], check=True)
subprocess.run(['docker', 'cp', manager + ':/tmp/smith-workspace-backup.db', str(destination / 'terminals.db')], check=True)
spec = importlib.util.spec_from_file_location('workspace', root / 'smith-workspace.py')
workspace = importlib.util.module_from_spec(spec)
spec.loader.exec_module(workspace)
workspace.call('/execute?wait=60', {'command': 'true'}, True)
instances = workspace.call('/api/v1/terminals/templates/smith-coding/instances')
running = [instance for instance in instances if instance['status'] == 'running']
if len(running) != 1:
    raise RuntimeError('Expected one running Smith workspace')
worker = 'terminal-' + running[0]['id']
inspection = json.loads(subprocess.check_output(['docker', 'inspect', worker]))[0]
mounts = [mount for mount in inspection['Mounts'] if mount['Destination'] == '/home/user']
(destination / 'home-mount.json').write_text(json.dumps(mounts, indent=2))
with (destination / 'workspace-files.tar.gz').open('wb') as archive:
    subprocess.run(['docker', 'exec', '-u', '0', worker, 'tar', '-C', '/home/user', '-czf', '-', '.'],
                   stdout=archive, stderr=subprocess.DEVNULL, check=True)
for name in ['smith', 'smith-code', 'smith-workspace']:
    shutil.copy2(Path.home() / '.local/bin' / name, destination / name)
unit = Path.home() / '.config/systemd/user/freyja-smith-code-web.service'
if unit.exists():
    shutil.copy2(unit, destination / unit.name)
shutil.copy2(root / 'smith-terminal-deployment.json', destination / 'deployment.json')
(destination / 'README.txt').write_text(
    'Private live backup. Database uses SQLite online backup; workspace files are a live snapshot. '
    'Stop affected workers/manager before restoring. Restore the manager DB to its terminals-data volume '
    'and workspace files to the dedicated /home/user mount recorded in home-mount.json. '
    'Preserve current data first. Restore launchers with executable permissions and matching pinned image; restore OpenWebUI '
    'connection from the separate frontend backup. Never publish manager credentials or user files.\n')
for path in destination.iterdir():
    path.chmod(0o600)
print(json.dumps({'backup': str(destination), 'manager_db_integrity': 'ok', 'workspace_files_saved': True}))
