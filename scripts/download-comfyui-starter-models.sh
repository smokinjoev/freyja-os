#!/usr/bin/env bash
set -euo pipefail

cd /home/joe/ComfyUI

curl -fLsS --retry 5 --retry-delay 5 -C - \
  -o models/checkpoints/sd_xl_base_1.0.safetensors \
  'https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0/resolve/main/sd_xl_base_1.0.safetensors?download=true'

curl -fLsS --retry 5 --retry-delay 5 -C - \
  -o models/checkpoints/ltxv-2b-0.9.8-distilled-fp8.safetensors \
  'https://huggingface.co/Lightricks/LTX-Video/resolve/main/ltxv-2b-0.9.8-distilled-fp8.safetensors?download=true'

curl -fLsS --retry 5 --retry-delay 5 -C - \
  -o models/clip/t5xxl_fp8_e4m3fn_scaled.safetensors \
  'https://huggingface.co/comfyanonymous/flux_text_encoders/resolve/main/t5xxl_fp8_e4m3fn_scaled.safetensors?download=true'
