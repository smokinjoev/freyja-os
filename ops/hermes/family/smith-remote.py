#!/usr/bin/env python3
"""Iris terminal entry points for the authoritative Smith on Atlas."""
import os
from pathlib import Path
import shlex
import sys

name = Path(sys.argv[0]).name
if name not in {'smith', 'smith-code', 'smith-workspace'}:
    raise SystemExit('Unknown Smith command')
command = shlex.join(['/home/joe/.local/bin/' + name, *sys.argv[1:]])
os.execvp('ssh', ['ssh', '-t' if sys.stdin.isatty() else '-T',
                  'joe@100.119.235.114', command])
