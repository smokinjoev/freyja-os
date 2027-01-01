#!/usr/bin/env python3
"""Add the generic Vulcan local-model endpoint to LibreChat configuration."""

from __future__ import annotations

import argparse
import os
from pathlib import Path


VULCAN_MODELS = [
    "external-ollama/gpt-oss-freyja:20b-64k",
    "external-ollama/gpt-oss:120b",
    "external-ollama/gpt-oss:20b",
    "external-ollama/hf.co/bartowski/Qwen_Qwen2.5-VL-32B-Instruct-GGUF:Q6_K",
    "external-ollama/minicpm-v:latest",
    "external-ollama/qwen2.5:72b",
    "external-ollama/qwen2.5vl:72b",
    "external-ollama/qwen3-coder-next:q4_K_M",
    "external-ollama/qwen3.5:122b-a10b",
    "external-ollama/qwen3.8:27b",
    "external-ollama/qwen3:30b-a3b",
]


def endpoint_block() -> str:
    models = "\n".join(f"      - {model}" for model in VULCAN_MODELS)
    return f"""  - name: Vulcan Local
    apiKey: ${{NEXUS_API_KEY}}
    baseURL: http://100.94.80.21:3939/v1
    models:
      default:
{models}
      fetch: false
    titleConvo: false
    summarize: false
    modelDisplayLabel: Vulcan Local
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    content = args.config.read_text()

    if "  - name: Vulcan Local\n" not in content:
        anchor = "webSearch:\n"
        if content.count(anchor) != 1:
            raise RuntimeError("Could not locate the webSearch endpoint boundary")
        content = content.replace(anchor, endpoint_block() + anchor)

    added = "  addedEndpoints:\n  - Vulcan Local\n"
    if added not in content:
        anchor = "modelSpecs:\n  prioritize: true\n"
        if content.count(anchor) != 1:
            raise RuntimeError("Could not locate modelSpecs.prioritize")
        content = content.replace(anchor, anchor + added)

    temporary = args.config.with_name(f".{args.config.name}.new")
    temporary.write_text(content)
    temporary.chmod(args.config.stat().st_mode & 0o777)
    os.replace(temporary, args.config)
    print(f"configured_models={len(VULCAN_MODELS)}")


if __name__ == "__main__":
    main()
