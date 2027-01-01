#!/usr/bin/env python3
"""CLI access to Smith's stock OpenTerminal workspace; no agent runtime here."""
import json
import os
import re
import subprocess
import sys
import urllib.request
import urllib.error

owner = os.environ.get('OPENWEBUI_USER_ID', '').strip()
if not owner:
    raise SystemExit('OPENWEBUI_USER_ID is required; no changes made.')

MANAGER = 'freyja-open-webui-atlas-terminals-1'
TEMPLATE = 'smith-coding'
USER = owner

def connection():
    container = json.loads(subprocess.check_output(['docker', 'inspect', MANAGER]))[0]
    env = dict(item.split('=', 1) for item in container['Config']['Env'] if '=' in item)
    network = container['NetworkSettings']['Networks']['freyja-open-webui-atlas_default']
    return 'http://' + network['IPAddress'] + ':3000', env['TERMINALS_API_KEY']

def call(path, body=None, execution=False):
    url, key = connection()
    headers = {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'}
    if execution:
        headers.update({'X-User-Id': USER, 'X-Terminal-Template-Id': TEMPLATE})
    request = urllib.request.Request(url + path,
        data=None if body is None else json.dumps(body).encode(), headers=headers)
    with urllib.request.urlopen(request, timeout=300) as response:
        return json.load(response)

def main():
    args = sys.argv[1:]
    if args and args[0] == 'run':
        if len(args) != 2:
            raise SystemExit('Usage: smith-workspace run "COMMAND"')
        print(json.dumps(call('/execute?wait=60', {'command': args[1]}, True)))
        return
    if args and args[0] == 'status':
        if len(args) != 2 or not re.fullmatch(r'[A-Za-z0-9_.-]+', args[1]):
            raise SystemExit('Usage: smith-workspace status PROCESS_ID')
        print(json.dumps(call('/execute/' + args[1] + '/status', execution=True)))
        return
    if args and args != ['shell']:
        raise SystemExit('Usage: smith-workspace [shell | run "COMMAND" | status PROCESS_ID]')
    call('/execute?wait=60', {'command': 'true'}, True)
    instances = call('/api/v1/terminals/templates/' + TEMPLATE + '/instances')
    running = [instance for instance in instances if instance['status'] == 'running']
    if len(running) != 1:
        raise SystemExit('Expected exactly one running Smith workspace')
    name = 'terminal-' + running[0]['id']
    if not re.fullmatch(r'terminal-[A-Za-z0-9_.-]+', name):
        raise SystemExit('Invalid worker identity')
    os.execvp('docker', ['docker', 'exec', '-it', '-u', 'user', '-w', '/home/user',
                         name, '/bin/bash', '-l'])

if __name__ == '__main__':
    try:
        main()
    except urllib.error.HTTPError as error:
        raise SystemExit('OpenTerminal request failed: HTTP ' + str(error.code)) from None
