"""Install Atlas launchers and coding skill without replacing Smith's memory."""
from pathlib import Path
import shutil
import json
import re
from datetime import datetime, timezone

root = Path('/home/joe/hermes-family')
backup = Path(json.loads((root / 'smith-terminal-deployment.json').read_text())['backup'])
path = Path('/home/joe/.local/bin/smith-workspace')
shutil.copy2(root / 'smith-workspace.py', path)
path.chmod(0o755)
path = Path('/home/joe/.local/bin/smith-code')
path.write_text('#!/bin/sh\nexec /home/joe/.local/bin/smith chat --skills smith-open-terminal "$@"\n')
path.chmod(0o755)
home = root / 'state/profiles/smith'
path = home / 'skills/software-development/smith-open-terminal/SKILL.md'
path.parent.mkdir(parents=True, exist_ok=True)
shutil.copy2(root / 'smith-open-terminal-SKILL.md', path)
config_path = home / 'config.yaml'
config_text = config_path.read_text()
agent_block = re.search(r'(?ms)^agent:\n(.*?)(?=^[A-Za-z_][^:\n]*:|\Z)', config_text)
if not agent_block:
    raise SystemExit('Smith config has no agent section; left it unchanged.')
agent_text = agent_block.group(1)
max_turns = re.search(r'(?m)^  max_turns: (\d+)\s*$', agent_text)
if not max_turns:
    raise SystemExit('Smith config has no agent.max_turns; left it unchanged.')
delegation = '''delegation:
  model: gpt-oss:20b
  max_iterations: 60
  child_timeout_seconds: 1200
  max_concurrent_children: 2
  max_spawn_depth: 1
  orchestrator_enabled: true
  subagent_auto_approve: false
'''
goals = '''goals:
  max_turns: 100
'''
old_delegation = '''delegation:
  max_iterations: 60
  child_timeout_seconds: 1200
  max_concurrent_children: 2
  max_spawn_depth: 1
  orchestrator_enabled: true
  subagent_auto_approve: false
'''
delegation_match = re.search(r'(?ms)^delegation:\n(?:[ \t]+.*\n)*', config_text)
goals_match = re.search(r'(?ms)^goals:\n(?:[ \t]+.*\n)*', config_text)
if max_turns.group(1) != '90' or not delegation_match or not goals_match:
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    shutil.copy2(config_path, backup / f'smith-config-{stamp}.yaml')
    agent_text = re.sub(r'(?m)^  max_turns: \d+\s*$', '  max_turns: 90', agent_text, count=1)
    config_text = config_text[:agent_block.start(1)] + agent_text + config_text[agent_block.end(1):]
    delegation_match = re.search(r'(?ms)^delegation:\n(?:[ \t]+.*\n)*', config_text)
    if not delegation_match:
        config_text = config_text.rstrip() + '\n\n' + delegation
    elif delegation_match.group(0) == old_delegation:
        config_text = config_text[:delegation_match.start()] + delegation + config_text[delegation_match.end():]
    elif delegation_match.group(0) != delegation:
        raise SystemExit('Smith config has custom delegation settings; inspect them before updating.')
    goals_match = re.search(r'(?ms)^goals:\n(?:[ \t]+.*\n)*', config_text)
    if not goals_match:
        config_text = config_text.rstrip() + '\n\n' + goals
    elif goals_match.group(0) != goals:
        raise SystemExit('Smith config already has goals settings; inspect them before updating.')
    config_path.write_text(config_text)
path = home / 'SOUL.md'
text = path.read_text()
if 'smith-open-terminal' not in text:
    shutil.copy2(path, backup / 'smith-SOUL.md')
    text += ('\nFor ordinary coding, load smith-open-terminal and run code, project file '
        'operations, dependencies and tests inside the persistent Smith Coding OpenTerminal '
        'workspace using /home/joe/.local/bin/smith-workspace. Your native terminal and file '
        'tools otherwise operate on the Atlas host; do not confuse the two. Keep independent '
        'host access for explicitly requested Atlas maintenance and recovery. The smith-code '
        'command launches your same Hermes profile with the coding skill preloaded; '
        'it is not another agent.\n')
    path.write_text(text)
print('Installed Atlas coding commands and same-profile Smith skill; approvals unchanged.')
