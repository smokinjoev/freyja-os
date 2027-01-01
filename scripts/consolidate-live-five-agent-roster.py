#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path

import yaml


VISIBLE_SLUGS = {"freyja", "cloyd", "benedict", "agent47", "jenna"}
FREYJA_MODEL = "gpt-oss-freyja:20b-64k"
QWEN4_MODEL = "qwen4:35b-a3b-q4_K_M"


def backup(path: Path, backup_dir: Path, stamp: str) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f"{path.name}.before-five-agent-consolidation-{stamp}"
    shutil.copy2(path, target)
    return target


def write_yaml(path: Path, payload: object) -> None:
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")


def update_env(path: Path, updates: dict[str, str]) -> None:
    lines = path.read_text(encoding="utf-8").splitlines()
    seen: set[str] = set()
    rendered: list[str] = []
    for line in lines:
        key = line.split("=", 1)[0] if "=" in line and not line.lstrip().startswith("#") else None
        if key in updates:
            rendered.append(f"{key}={updates[key]}")
            seen.add(key)
        else:
            rendered.append(line)
    rendered.extend(f"{key}={value}" for key, value in updates.items() if key not in seen)
    path.write_text("\n".join(rendered) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Consolidate live OpenWebUI, LibreChat, and Hermes roster configuration.")
    parser.add_argument("--hermes-root", type=Path, default=Path("/home/joe/hermes-family"))
    parser.add_argument("--librechat-yaml", type=Path, default=Path("/home/joe/librechat/librechat.yaml"))
    parser.add_argument("--openweb-env", type=Path, default=Path("/home/joe/freyja-os/deploy/compose/open-webui/.env"))
    args = parser.parse_args()
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    backup_dir = args.hermes_root / "backups" / f"five-agent-consolidation-{stamp}"

    agents_path = args.hermes_root / "agents.private.json"
    freyja_config_path = args.hermes_root / "state" / "config.yaml"
    qwen_profile_paths = [args.hermes_root / "state" / "profiles" / slug / "config.yaml" for slug in ("cloyd", "benedict", "agent47", "jenna")]
    paths = [agents_path, freyja_config_path, *qwen_profile_paths, args.librechat_yaml, args.openweb_env]
    backups = [str(backup(path, backup_dir, stamp)) for path in paths]

    agents = json.loads(agents_path.read_text(encoding="utf-8"))
    visible = [agent for agent in agents if agent.get("slug") in VISIBLE_SLUGS]
    if {agent.get("slug") for agent in visible} != VISIBLE_SLUGS:
        raise RuntimeError("live Hermes agent manifest does not contain the settled five-agent roster")
    agents_path.write_text(json.dumps(visible, indent=2) + "\n", encoding="utf-8")

    freyja_config = yaml.safe_load(freyja_config_path.read_text(encoding="utf-8"))
    freyja_config["model"].update(
        {
            "default": FREYJA_MODEL,
            "provider": "custom",
            "base_url": "http://100.94.80.21:11434/v1",
            "api_key": "ollama",
            "context_length": 65536,
            "ollama_num_ctx": 65536,
        }
    )
    write_yaml(freyja_config_path, freyja_config)

    for profile_path in qwen_profile_paths:
        profile = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
        profile["model"]["context_length"] = 131072
        write_yaml(profile_path, profile)

    librechat = yaml.safe_load(args.librechat_yaml.read_text(encoding="utf-8"))
    custom = (librechat.get("endpoints") or {}).get("custom") or []
    librechat["endpoints"]["custom"] = [endpoint for endpoint in custom if endpoint.get("name") != "Hermes Agent Smith"]
    write_yaml(args.librechat_yaml, librechat)

    update_env(
        args.openweb_env,
        {
            "DEFAULT_MODELS": "agent/freyja",
            "OPEN_WEBUI_FREYJA5_AGENT_MODELS": "agent/freyja,agent/cloyd-gibbler,agent/benedict,agent/agent-47,agent/jennacide",
            "OPEN_WEBUI_WORKSPACE_MODEL_IDS": "agent/freyja,agent/cloyd-gibbler,agent/benedict,agent/agent-47,agent/jennacide,agent/freyja-coder,agent/benedict-paralegal",
            "OPENAI_QWEN4_BASE_URL": "http://100.94.80.21:11437/v1",
            "OPENAI_QWEN4_API_KEY": "ollama",
            "OPEN_WEBUI_QWEN4_MODELS": QWEN4_MODEL,
        },
    )

    print(
        json.dumps(
            {
                "ok": True,
                "visible_agents": [agent["name"] for agent in visible],
                "freyja_model": FREYJA_MODEL,
                "freyja_base_model": "gpt-oss:20b",
                "other_model": QWEN4_MODEL,
                "backups": backups,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
