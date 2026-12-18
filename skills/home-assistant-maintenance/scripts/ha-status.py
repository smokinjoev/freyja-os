#!/usr/bin/env python3
"""Read-only Atlas Home Assistant health summary; no third-party host packages."""
import argparse
import json
import os
import subprocess
import sys
import urllib.request


def home_assistant_container():
    return os.environ.get('FREYJA_HA_CONTAINER', 'homeassistant')


def docker_json(*args):
    result = subprocess.run(
        ['docker', *args], capture_output=True, text=True, timeout=25
    )
    if result.returncode:
        raise RuntimeError('Docker inspection failed (details suppressed)')
    return json.loads(result.stdout)[0]


def token_candidates():
    token = os.environ.get('HOME_ASSISTANT_ACCESS_TOKEN')
    if token:
        yield token
        return
    seen = set()
    for name in os.environ.get(
        'FREYJA_HA_TOKEN_CONTAINERS',
        'freyja3-agent-gateway-1,freyja5-gateway-1,freyja-director-atlas-director-1',
    ).split(','):
        name = name.strip()
        if not name:
            continue
        try:
            config = docker_json('inspect', name)['Config']
        except (RuntimeError, subprocess.TimeoutExpired):
            continue
        env = dict(item.split('=', 1) for item in config.get('Env', []) if '=' in item)
        token = env.get('HOME_ASSISTANT_ACCESS_TOKEN') or env.get('HOME_ASSISTANT_TOKEN')
        if token and token not in seen:
            seen.add(token)
            yield token


# Runs inside the existing container where aiohttp is already installed. Token is
# sent on stdin, never argv, environment, a file, or returned in diagnostics.
PROBE = r'''
import asyncio, aiohttp, json, sys

class AuthenticationError(Exception):
    pass

async def probe(token):
    timeout = aiohttp.ClientTimeout(total=30)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        base = 'http://127.0.0.1:8123'
        headers = {'Authorization': 'Bearer ' + token}
        async with session.get(base + '/', allow_redirects=False) as response:
            frontend = response.status
        async with session.get(base + '/api/config', headers=headers) as response:
            response.raise_for_status()
            config = await response.json()
        async with session.get(base + '/api/states', headers=headers) as response:
            response.raise_for_status()
            states = await response.json()
        async with session.ws_connect(base + '/api/websocket') as ws:
            await ws.receive_json(timeout=10)
            await ws.send_json({'type': 'auth', 'access_token': token})
            if (await ws.receive_json(timeout=10)).get('type') != 'auth_ok':
                raise AuthenticationError()
            results = []
            for i, command in enumerate(('config_entries/get', 'repairs/list_issues'), 1):
                await ws.send_json({'id': i, 'type': command})
                result = await ws.receive_json(timeout=15)
                if result.get('id') != i or not result.get('success'):
                    raise RuntimeError('Status command failed')
                results.append(result['result'])
        entries = [{k: e.get(k) for k in ('entry_id', 'domain', 'state', 'disabled_by')}
                   for e in results[0]]
        issues = [{k: e.get(k) for k in ('domain', 'issue_id', 'severity', 'ignored',
                                       'breaks_in_ha_version')}
                  for e in results[1]['issues']]
        return {'core': {k: config.get(k) for k in ('version', 'state', 'safe_mode')},
                'frontend_http': frontend, 'entries': entries, 'repairs': issues,
                'entity_count': len(states),
                'entity_availability': {
                    e['entity_id']: e['state'] if e['state'] in ('unknown', 'unavailable')
                    else 'available' for e in states}}

try:
    token = json.loads(sys.stdin.readline())['token']
    print(json.dumps(asyncio.run(probe(token))))
except Exception as exc:
    auth = isinstance(exc, AuthenticationError) or (
        isinstance(exc, aiohttp.ClientResponseError) and exc.status in (401, 403))
    print(json.dumps({'probe_error': 'authentication' if auth else type(exc).__name__}))
    sys.exit(2)
'''


def run_probe():
    for token in token_candidates():
        result = subprocess.run(
            ['docker', 'exec', '-i', home_assistant_container(), 'python', '-c', PROBE],
            input=json.dumps({'token': token}) + '\n', capture_output=True,
            text=True, timeout=90,
        )
        try:
            data = json.loads(result.stdout)
        except ValueError:
            raise RuntimeError('Health probe returned invalid output') from None
        if result.returncode == 0 and 'probe_error' not in data:
            return data
        if data.get('probe_error') != 'authentication':
            raise RuntimeError('Authenticated health probe failed (details suppressed)')
    raise RuntimeError('No working existing Home Assistant API credential found')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--latest', action='store_true', help='Check GitHub stable release metadata')
    args = parser.parse_args()
    report = {}
    try:
        container = docker_json('inspect', home_assistant_container())
        report['container'] = {
            'image_id': container['Image'],
            'status': container['State']['Status'],
            'restart_count': container['RestartCount'],
            'version_label': container['Config'].get('Labels', {}).get('io.hass.version'),
        }
        report.update(run_probe())
        if args.latest:
            request = urllib.request.Request(
                'https://api.github.com/repos/home-assistant/core/releases/latest',
                headers={'User-Agent': 'smith-home-assistant-maintenance'},
            )
            with urllib.request.urlopen(request, timeout=20) as response:
                release = json.load(response)
            if release.get('prerelease') or release.get('draft'):
                raise RuntimeError('Stable release lookup returned a non-stable release')
            report['latest_stable'] = {
                'version': release['tag_name'], 'url': release['html_url'],
            }
        print(json.dumps(report, indent=2))
        return 0
    except Exception as exc:
        report['inspection_error'] = type(exc).__name__
        print(json.dumps(report, indent=2))
        return 2


if __name__ == '__main__':
    sys.exit(main())
