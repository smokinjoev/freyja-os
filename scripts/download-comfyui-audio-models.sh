#!/usr/bin/env bash
set -euo pipefail

cd /home/joe/ComfyUI

curl -fLsS --retry 5 --retry-delay 5 -C - \
  -o models/checkpoints/ace_music_v1_flash_int8_convrot.safetensors \
  'https://huggingface.co/Comfy-Org/ACE-Music-V1-Flash/resolve/main/checkpoints/ace_music_v1_flash_int8_convrot.safetensors'
