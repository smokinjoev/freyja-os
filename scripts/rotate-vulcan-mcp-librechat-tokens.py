#!/usr/bin/env python3
"""Rotate LibreChat-class Vulcan MCP credentials without changing identities."""

from __future__ import annotations

import argparse
import json
import os
import tempfile
import secrets
from pathlib import Path


def atomic_private_write(path: Path, content: str) -> None:
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temporary:
        temporary.write(content)
    os.replace(temporary.name, path)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tokens", type=Path, required=True)
    parser.add_argument("--identities-env", type=Path, required=True)
    parser.add_argument("--mapping-output", type=Path, required=True)
    args = parser.parse_args()

    token_data = json.loads(args.tokens.read_text())
    librechat = token_data["librechat"]
    old_to_new = {
        old: secrets.token_urlsafe(48)
        for old in librechat.values()
    }
    token_data["librechat"] = {
        name: old_to_new[token]
        for name, token in librechat.items()
    }

    prefix = "FREYJA_VULCAN_MCP_IDENTITIES_JSON="
    line = args.identities_env.read_text().strip()
    if not line.startswith(prefix):
        raise RuntimeError("Unexpected identities environment format")
    encoded_identities = line.removeprefix(prefix)
    shell_quoted = encoded_identities.startswith("'") and encoded_identities.endswith("'")
    if shell_quoted:
        encoded_identities = encoded_identities[1:-1]
    identities = json.loads(encoded_identities)
    for old, new in old_to_new.items():
        if old not in identities:
            raise RuntimeError("A LibreChat credential is missing from the identity map")
        identities[new] = identities.pop(old)

    atomic_private_write(
        args.mapping_output,
        json.dumps(old_to_new, sort_keys=True) + "\n",
    )
    atomic_private_write(
        args.tokens,
        json.dumps(token_data, indent=2, sort_keys=True) + "\n",
    )
    atomic_private_write(
        args.identities_env,
        prefix
        + ("'" if shell_quoted else "")
        + json.dumps(identities, separators=(",", ":"), sort_keys=True)
        + ("'" if shell_quoted else "")
        + "\n",
    )
    print(f"rotated={len(old_to_new)}")


if __name__ == "__main__":
    main()
