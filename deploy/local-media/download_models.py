"""Run once online, then serve exclusively from these pinned local weights."""
from huggingface_hub import snapshot_download
import subprocess
import sys
from pathlib import Path

MODELS = [
    ("stabilityai/sd-turbo", "b261bac6fd2cf515557d5d0707481eafa0485ec2",
     ["*.json", "*/*.txt", "*/*.fp16.safetensors"]),
    ("facebook/musicgen-small", "4c8334b02c6ec4e8664a91979669a501ec497792",
     ["*.json", "*.model", "model.safetensors"]),
    ("cvssp/audioldm-s-full-v2", "feeb3d14203495a4b6ac0893cbdedb2159b4819c",
     ["*.json", "*/*.txt", "*/*.model", "*/*.safetensors"]),
]
for repo, revision, patterns in MODELS:
    print("Downloading", repo, revision, flush=True)
    snapshot_download(repo, revision=revision, allow_patterns=patterns, max_workers=3)
voice_dir = Path.home() / ".local/share/freyja-media/voices"
voice_dir.mkdir(parents=True, exist_ok=True)
subprocess.run([sys.executable, "-m", "piper.download_voices", "en_US-lessac-medium", "en_US-amy-medium"], cwd=voice_dir, check=True)
