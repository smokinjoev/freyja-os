# Open WebUI on Atlas

This Compose target runs Open WebUI as a user-facing web UI on Atlas while
keeping Atlas Freyja as the control-plane authority and Vulcan as compute.

Policy: Open WebUI lists the approved model catalog. The backend keeps Vulcan
residency conservative by default, while allowing the daily qwen 27B model and
the qwen coder model to stay resident together.

Planned model catalog:

| Role | Model |
| --- | --- |
| Hot daily/tool model | `qwen3.8:27b` |
| Fast general chat | `gpt-oss-freyja:20b-analysis-prefill` |
| Reasoning agent candidate | `qwen3:30b-a3b` |
| Coding | `qwen3-coder-next:q4_K_M` |
| GPT OSS small | `gpt-oss:20b` or `gpt-oss-freyja:20b-analysis-prefill` |
| GPT OSS large | `gpt-oss:120b` |

Open WebUI may show these models in its picker. The intentionally hot resident
chat/tool model is `qwen3.8:27b`; the compatible coding resident is
`qwen3-coder-next:q4_K_M`. Larger or specialized models stay available on
demand but should not remain resident accidentally.

Fallback rule: Iris/Ollama is only a 7B/12B-class fallback tier. The 20B, 30B,
coder, 72B, and 120B roles are Vulcan-only unless another machine with enough
memory is added.

Default topology:

```text
browser/PWA clients -> Atlas Open WebUI -> Vulcan OpenAI-compatible endpoint
```

Freyja remains the Atlas control plane. Main Freyja Director is healthy on
Atlas, but it does not currently expose OpenAI-compatible `/v1/models`
endpoints for Open WebUI.

## Start

On Atlas:

```bash
cp deploy/compose/open-webui/.env.example deploy/compose/open-webui/.env
chmod 600 deploy/compose/open-webui/.env
sed -i "s/replace-with-random-hex/$(openssl rand -hex 32)/" deploy/compose/open-webui/.env
sed -i "s/replace-with-random-secret/$(openssl rand -hex 32)/" deploy/compose/open-webui/.env
docker compose --env-file deploy/compose/open-webui/.env \
  -f deploy/compose/open-webui/compose.yaml config
docker compose --env-file deploy/compose/open-webui/.env \
  -f deploy/compose/open-webui/compose.yaml up -d
```

Atlas-local Ollama is connected directly from Open WebUI through `host.docker.internal:11434`, alongside the remote models served by the model proxy.

Then open:

```text
http://<atlas-tailscale-host>:3001
```

For unified household sign-in through Authentik, follow
[`../authentik/README.md`](../authentik/README.md). OAuth is disabled and the
local login form remains enabled by default for a rollback-safe migration.

## Provider

The default `.env.example` points Open WebUI to the local Atlas model-proxy.
The model-proxy uses Vulcan Nexus as the primary family/chat model authority
and maps familiar Ollama model names to Nexus canonical IDs. Coding traffic is
routed to the dedicated Vulcan coder runtime so it cannot evict the family chat
model:

```text
OPENAI_API_BASE_URL=http://model-proxy:8080/v1
OPENAI_API_KEY=not-needed
DEFAULT_MODELS=qwen3.8:27b
OPEN_WEBUI_APPROVED_MODELS=qwen3.8:27b,qwen2.5vl:72b,qwen3:30b-a3b,qwen3-coder-next:q4_K_M,gpt-oss:20b,gpt-oss-freyja:20b-analysis-prefill,gpt-oss:120b
OPEN_WEBUI_FALLBACK_MODELS=qwen2.5:7b
OPENAI_PRIMARY_BASE_URL=http://100.94.80.21:3939/v1
OPENAI_PRIMARY_API_KEY_FILE=/Users/freyja/.local/state/freyja/gateway-remote/msty-nexus-token
OPENAI_CODER_BASE_URL=http://100.94.80.21:11436/v1
OPENAI_CODER_OLLAMA_BASE_URL=http://100.94.80.21:11436
OPEN_WEBUI_CODER_MODELS=qwen3-coder-next:q4_K_M
```

`DEFAULT_MODELS` only controls the initial Open WebUI default. Runtime model
choice belongs to Open WebUI; the proxy preserves the selected request model
and unloads non-compatible resident Vulcan models before forwarding chat.

Vulcan policy: Ollama is the canonical model runtime. Msty Nexus is the shared
preset/routing layer over the primary family/chat Ollama service. Ollama is
configured conservatively, with qwen3.8 warmed by `freyja-hot-model-warm.timer`.
Smith and direct coding traffic use the separate `freyja-ollama-multi` runtime
on Vulcan port `11436`; that split lets `qwen3.8:27b` and
`qwen3-coder-next:q4_K_M` stay resident without fighting one scheduler's system
RAM guard. The Ollama context cap is `16384` for normal serving so
OpenAI-compatible calls do not
accidentally allocate the full 262k context. Vulcan exposes an AMD
Strix/Krackan/Strix Halo NPU at `/dev/accel0` with the `amdxdna` driver, but
normal LLM serving remains on the Radeon GPU.

The model proxy checks Vulcan Nexus first and Iris second. Iris fallback is only
for 7B/12B-class active models installed on Iris. DNS, socket, and other connection
failures from any upstream are returned as bounded JSON errors instead of
disconnecting the Open WebUI client.

The model proxy includes a narrow reasoning-output adapter for local models
such as `gpt-oss:120b` that sometimes return useful text in an
OpenAI-compatible `reasoning` field while leaving assistant `content` empty.
For non-streaming chat completions, the proxy promotes nonempty `reasoning` to
visible `content` only when `content` is empty. Normal responses with existing
assistant content are left unchanged.

## Images and Songs

Atlas Ollama models are available alongside the remote models. The `Qwen 3.8 Tools` model and a new `Atlas Local Hermes 3 + MusicGen` model expose the `generate_music` tool backed by the cached `facebook/musicgen-small` model. Generated 5–20 second WAVs are saved into the signed-in user's private Open WebUI files. MusicGen runs on Atlas CPU, so generation can take a few minutes.

Open WebUI image generation uses ComfyUI running locally on the Mac mini with the SDXL Turbo checkpoint. The ComfyUI UI/backend binds only to Mac loopback at `127.0.0.1:8188`. Caddy exposes the needed API and WebSocket routes on the Mac Tailscale IP at `100.115.228.56:8189`, accepts only Atlas's Tailscale IP (`100.119.235.114`), and returns 403 to other source IPs. Both ComfyUI and Caddy are managed by per-user LaunchAgents on the Mac mini. Open WebUI is configured for `sd_xl_turbo_1.0_fp16.safetensors` at 512x512 and 4 steps. The model is covered by Stability AI's non-commercial research community license; check the [model card and license](https://huggingface.co/stabilityai/sdxl-turbo) before commercial use.

A ChatGPT subscription cannot be used as an OpenAI API key for Open WebUI; ChatGPT and API billing are separate. OpenAI models and hosted image generation in Open WebUI require API access configured separately.

## Web Search and Voice

Web search is enabled and uses the configured Ollama Cloud search provider; a live search returned results. Speech-to-text uses local Whisper `base`, with its model cached in Open WebUI. Text-to-speech is configured for local Transformers/SpeechT5, and the chat permissions allow speech input, read-aloud, and voice calls. SpeechT5 weights may download the first time TTS is used.

Home Assistant runs in the Atlas `homeassistant` container. Iris Core on the Mac mini is the Home Assistant policy layer. Open WebUI exposes only Iris read-only tools (`get_home_entity_state` and `list_home_entities`) to the Qwen Tools and Atlas Local Hermes models; the Core connection was restored to the canonical staging runtime after the old checkout path disappeared. A read from the Open WebUI container returned live Home Assistant entities. The tool has no device-control operation and does not store a Home Assistant token.

## Default Model Change Procedure

1. Pick the default model.
2. Use the switch helper:

```bash
deploy/compose/open-webui/switch-model.sh <model-id>
```

Or set the default in `deploy/compose/open-webui/.env` manually:

```text
DEFAULT_MODELS=<model-id>
```

3. Recreate Open WebUI:

```bash
docker compose --env-file deploy/compose/open-webui/.env \
  -f deploy/compose/open-webui/compose.yaml up -d
```

4. Check Vulcan residency:

```bash
curl http://100.94.80.21:8088/api/ps
```

If anything outside the compatible resident pair is present, or if qwen3.8 is
not hot after normal use, unload the unwanted model from Vulcan before
continuing:

```bash
scripts/vulcan-operator.py loaded
scripts/vulcan-operator.py unload-profile reason --yes
```

For now, when ending an Open WebUI work session, leave the last active model
warm on Vulcan instead of unloading it immediately.

## Open Terminal

The compose stack runs Open Terminal on the private Docker network only. In
Open WebUI, configure it under Admin Settings > Admin > Integrations > Open
Terminal:

```text
URL: http://open-terminal:8000
Auth Type: Bearer
API Key: value of OPEN_TERMINAL_API_KEY from deploy/compose/open-webui/.env
```

Do not use `localhost` for this URL; from the Open WebUI container, the service
name is `open-terminal`.

## Update

For a quick update of only Open WebUI, run on Atlas:

```bash
python3 /home/joe/freyja-os/ops/openwebui/update.py
```

This pulls the configured image channel, preserves the live environment and port, saves the old image with a rollback tag, backs up the stopped data volume under `~/.local/state/openwebui-backups/`, and waits for the replacement container to become healthy. The current channel is `main` (rolling). Backups include private application data and should remain private. For rollback after database migrations, restore both the saved image and matching data backup.


```bash
docker compose --env-file deploy/compose/open-webui/.env \
  -f deploy/compose/open-webui/compose.yaml pull
docker compose --env-file deploy/compose/open-webui/.env \
  -f deploy/compose/open-webui/compose.yaml up -d
```

The `open-webui` Docker volume preserves `/app/backend/data` across container
recreates.


### Search context and retries (2026-11-22)

The startup patch limits native `search_web` snippets to 3,000 characters per
result, preserving titles and links. The model proxy applies the same bound to
saved `search_web` tool results when conversation history is resent. It leaves
stored chats, other tool results, and all tool definitions unchanged. Full-page
reads remain available through `fetch_url`.

The proxy waits up to 300 seconds for inference (`UPSTREAM_TIMEOUT_SECONDS` in
its process environment), while model-list checks retain their short timeout.
Backend errors are preserved instead of being replaced by an unavailable-model
message. Vulcan's `qwen3.8:27b` model has `num_ctx=65536`; its original model tag
is saved as `qwen3.8:27b-before-context-fix-20261122`. Replacing that model from a
registry may reset this model-level context setting.
