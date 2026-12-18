"""Back up, persist and apply the OpenWebUI Hermes stream compatibility fix."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess

os.umask(0o077)
root = Path('/home/joe/hermes-family')
source = root / 'openweb-feedback'
container = 'freyja-open-webui-atlas-open-webui-1'
backup = root / 'backups' / ('openweb-feedback-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
backup.mkdir(mode=0o700)
override = Path('/home/joe/freyja-os/deploy/compose/open-webui/neo-media.override.json')
shutil.copy2(override, backup / override.name)
for name in ['routers/openai.py', 'utils/session_pool.py', 'utils/context_compaction.py', 'utils/hermes_feedback.py']:
    subprocess.run(['docker', 'cp', container + ':/app/backend/open_webui/' + name,
                    str(backup / Path(name).name)], check=True)
inspection = json.loads(subprocess.check_output(['docker', 'inspect', container]))[0]
mounted = any(item['Destination'] == '/app/patches/hermes-feedback' for item in inspection['Mounts'])
if not mounted:
    subprocess.run(['docker', 'exec', container, 'mkdir', '-p', '/app/patches/hermes-feedback'], check=True)
    for name in ['hermes_feedback.py', 'patch_openweb_feedback.py', 'test_hermes_feedback.py']:
        subprocess.run(['docker', 'cp', str(source / name), container + ':/app/patches/hermes-feedback/' + name], check=True)
subprocess.run(['docker', 'exec', container, 'python', '/app/patches/hermes-feedback/patch_openweb_feedback.py'], check=True)
subprocess.run(['docker', 'exec', '-e', 'PYTHONPATH=/app/backend', container, 'python', '/app/patches/hermes-feedback/test_hermes_feedback.py'], check=True)
config = json.loads(override.read_text())
service = config['services']['open-webui']
mount = str(source) + ':/app/patches/hermes-feedback:ro'
volumes = service.setdefault('volumes', [])
if mount not in volumes:
    volumes.append(mount)
prefix = 'python /app/patches/hermes-feedback/patch_openweb_feedback.py && '
command = service.get('command')
if not command:
    command = json.loads(subprocess.check_output(['docker', 'inspect', container]))[0]['Config']['Cmd']
if isinstance(command, str):
    command = shlex.split(command)
if not any(prefix in part for part in command):
    if len(command) == 3 and command[1] in ['-c', '-lc']:
        command[2] = prefix + command[2]
    else:
        command = ['/bin/sh', '-c', prefix + 'exec ' + shlex.join(command)]
service['command'] = command
override.write_text(json.dumps(config, indent=2))
override.chmod(0o600)
print(json.dumps({'backup': str(backup), 'startup_hook_persisted': True}), flush=True)
subprocess.run(['docker', 'restart', container], check=True, stdout=subprocess.DEVNULL, timeout=90)
