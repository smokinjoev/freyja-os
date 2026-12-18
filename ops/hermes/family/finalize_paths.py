from pathlib import Path
import json
import re

root = Path('/home/joe/hermes-family')
plans = json.loads((root / 'agents.private.json').read_text())
media = json.loads(Path('/home/joe/hermes-neo-pilot/state/sandboxes/docker/default/home/.config/neo-media.json').read_text())
for agent in plans:
    home = Path(agent['home'])
    old = home / 'skills/household/neo-local-media'
    new = home / 'skills/household/family-local-media'
    if old.exists() and not new.exists():
        old.rename(new)
    path = new / 'SKILL.md'
    text = path.read_text().replace('neo-local-media', 'family-local-media')
    text = text.replace('For repository coding use core opencode.run', 'Prefer native file/terminal tools for coding in your own workspace. Core OpenCode is an optional helper for the Iris repository; use opencode.run')
    text = text.replace('json.loads(Path("/root/.config/neo-media.json").read_text())', 'json.loads((Path.home() / ".config/hermes-family-media.json").read_text())')
    text = text.replace('Path("/published") / filename', '(Path("/published") if Path("/published").is_dir() else Path("/home/joe/librechat/images/neo")) / filename')
    for code in re.findall(r'```python\n(.*?)```', text, flags=re.S):
        compile(code, str(path), 'exec')
    path.write_text(text)
    path = home / 'sandboxes/docker/default/home/.config/hermes-family-media.json'
    path.write_text(json.dumps(media)); path.chmod(0o600)
    path = home / 'SOUL.md'
    text = path.read_text().replace('neo-local-media', 'family-local-media')
    if agent['slug'] == 'smith':
        text = re.sub(r'(?<![\w/])/workspace\b', str(home / 'sandboxes/docker/default/workspace'), text).replace('/family-memory', str(root / 'shared'))
        text = text.replace('A chat terminal is an isolated Docker workspace on Atlas, not Iris or the Atlas host.', 'Your terminal runs directly on the Atlas host. The other family agents use isolated Docker workspaces.')
        memory = home / 'memories/MEMORY.md'
        memory.write_text(re.sub(r'(?<![\w/])/workspace\b', str(home / 'sandboxes/docker/default/workspace'), memory.read_text()))
    path.write_text(text)
path = Path('/home/joe/.config/hermes-family-media.json')
path.write_text(json.dumps(media)); path.chmod(0o600)
print('Configured shared media skill for Docker agents and Smith local terminal')
