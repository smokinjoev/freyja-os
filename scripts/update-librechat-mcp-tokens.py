#!/usr/bin/env python3
"""Replace rotated MCP credentials in an existing LibreChat YAML file."""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--mapping", type=Path, required=True)
    args = parser.parse_args()

    content = args.config.read_text()
    mapping = json.loads(args.mapping.read_text())
    for old, new in mapping.items():
        count = content.count(old)
        if count != 1:
            raise RuntimeError(f"Expected one LibreChat occurrence, found {count}")
        content = content.replace(old, new)

    with tempfile.NamedTemporaryFile(mode="w", dir=args.config.parent, delete=False) as temporary:
        temporary.write(content)
    os.replace(temporary.name, args.config)
    print(f"updated={len(mapping)}")


if __name__ == "__main__":
    main()
