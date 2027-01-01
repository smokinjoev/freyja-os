#!/usr/bin/env python3
"""Publish a clean Iris development branch via Vulcan's existing GitHub access."""
from __future__ import annotations

import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
IRIS_REPO = Path('/Users/freyja/freyja-dev')
VULCAN = 'joe@100.94.80.21'


def publication_script(branch: str, revision: str) -> str:
    # Values are Python literals passed over stdin, never interpolated in shell code.
    return f'''import subprocess
branch = {branch!r}
expected = {revision!r}
repo = '/home/joe/freyja-dev'
source = 'ssh://freyja@100.115.228.56/Users/freyja/freyja-dev'
ref = 'refs/remotes/iris-development/' + branch
def git(*args):
    return subprocess.check_output(['git', '-C', repo, *args], text=True).strip()
git('check-ref-format', 'refs/heads/' + branch)
# Noninteractive SSH lacks the desktop agent; select the existing Iris key.
git('-c', 'core.sshCommand=ssh -o BatchMode=yes -o IdentitiesOnly=yes -i /home/joe/.ssh/vulcan_to_iris_ed25519',
    'fetch', '--no-tags', source, 'refs/heads/' + branch + ':' + ref)
if git('rev-parse', ref) != expected:
    raise SystemExit('Iris changed during publication; inspect both copies and retry.')
# Normal push rejects a non-fast-forward; it never rewrites shared history.
subprocess.run(['git', '-C', repo, 'push', 'origin', expected + ':refs/heads/' + branch], check=True)
'''


def main() -> None:
    if REPO != IRIS_REPO:
        raise SystemExit('This relay is for ~/freyja-dev on Iris; use git push on Vulcan.')
    def git(*args: str) -> str:
        return subprocess.check_output(['git', '-C', str(REPO), *args], text=True).strip()
    if git('status', '--porcelain'):
        raise SystemExit('Commit or preserve local changes before publishing; checkout is dirty.')
    branch = git('branch', '--show-current')
    if branch != 'main' and not branch.startswith('codex/'):
        raise SystemExit('The relay publishes main and codex/* development branches only.')
    git('check-ref-format', 'refs/heads/' + branch)
    revision = git('rev-parse', 'HEAD')
    subprocess.run(
        ['ssh', '-J', 'joe@100.119.235.114', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', VULCAN, 'python3', '-'],
        input=publication_script(branch, revision), text=True, check=True,
    )
    git('fetch', 'origin', branch)
    print(f'Published {branch} at {revision[:12]}; on Vulcan run git pull --ff-only.')


if __name__ == '__main__':
    main()
