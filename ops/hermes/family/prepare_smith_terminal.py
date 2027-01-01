"""Provision Smith's stock persistent OpenTerminal template on Atlas."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import urllib.request

sys.path.insert(0, str(Path(__file__).parent))
from importlib.machinery import SourceFileLoader
workspace = SourceFileLoader('smith_workspace', str(Path(__file__).parent / 'smith-workspace.py')).load_module()
os.umask(0o077)
root = Path('/home/joe/hermes-family')
backup = root / 'backups' / ('smith-terminal-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
backup.mkdir(mode=0o700)
manager = workspace.MANAGER
subprocess.run(['docker', 'exec', manager, 'python', '-c',
    "import sqlite3; s=sqlite3.connect('/app/data/terminals.db'); d=sqlite3.connect('/tmp/before-smith.db'); s.backup(d);d.close();s.close()"], check=True)
subprocess.run(['docker', 'cp', manager + ':/tmp/before-smith.db', str(backup / 'terminals.db')], check=True)
image = json.loads(subprocess.check_output(['docker', 'image', 'inspect',
    'ghcr.io/open-webui/open-terminal:latest']))[0]['RepoDigests'][0]
templates = workspace.call('/api/v1/terminals/templates')
if not any(t['id'] == workspace.TEMPLATE for t in templates):
    workspace.call('/api/v1/terminals/templates', {'id': workspace.TEMPLATE, 'data': {
        'name': 'Smith Coding', 'scope': 'user', 'image': image,
        'cpu_limit': '2', 'memory_limit': '4Gi', 'idle_timeout_minutes': 0,
        'env': {'OPEN_TERMINAL_ENABLE_AGENTS': 'false'}}})
_, key = workspace.connection()
plan = backup / 'terminal-connection.private.json'
plan.write_text(json.dumps({'key': key}))
subprocess.run(['docker', 'cp', str(plan),
    'freyja-open-webui-atlas-open-webui-1:/tmp/smith-terminal-connection.private.json'], check=True)
(root / 'smith-terminal-deployment.json').write_text(json.dumps({
    'template': workspace.TEMPLATE, 'image': image, 'backup': str(backup),
    'files': 'Persistent user-scoped home; no host project or Docker socket mounted',
    'idle_timeout_minutes': 0}, indent=2))
print(json.dumps({'template': workspace.TEMPLATE, 'image': image, 'backup': str(backup)}))
