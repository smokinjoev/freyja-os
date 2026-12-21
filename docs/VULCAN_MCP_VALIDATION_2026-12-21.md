# Vulcan MCP validation — 2026-12-21

## Observed result

- MCP initialized successfully through Atlas Open WebUI and advertised only `tools.search`, `tools.call`, and `tools.profile`.
- Catalog health reported 72 capabilities: 69 current Director tools, two Vulcan media tools, and one bounded coding-status adapter.
- Cloyd/Qwen 4 selected the gateway for image generation, music generation, Apple Music, weather, coding status, and memory prompts. Ordinary chat returned a joke without a tool call.
- Initial ordinary-chat prompt size fell from approximately 2,875 tokens with the old eight bundles to 1,853 tokens after the single-gateway cutover. Tool-request initial prompts were approximately 1,850–2,500 tokens depending on cache state and injected discovery text.

## Backend checks

| Case | Result | Observed latency |
|---|---|---:|
| Image generation | PNG content block, 568,646 bytes | 9.805 s |
| Music generation | WAV content block, 188,204 bytes | 17.919 s |
| Weather | Live Open-Meteo Boston response | 0.74–0.85 s backend |
| Coding status | Bounded queue/runtime/diagnostic response | under 0.1 s backend |
| Scoped memory | Director authorization passed and returned a scoped result | under 0.1 s backend |
| Apple Music playback | Blocked with `approval_required` before MacAgent execution | under 0.1 s |
| Missing tool | Explicit `tool_not_found`; no false backend execution claim | under 0.1 s |
| Ordinary chat | Correct answer/joke; no tool call | 1.2–3.4 s model response |

Gateway process steady-state RSS was approximately 38–41 MiB during protocol tests, with `MemoryMax=256M` and zero service restarts. Media workers retain their existing serialized execution and 12 GiB service limit.

Repeated discovery and weather calls succeeded. A stopped/unreachable backend is returned as `backend_unavailable` or `backend_error` with elapsed time; stale cached catalog data may still be searched for up to 30 seconds, but execution failures are not described as successes.

## Model compatibility hardening

Qwen 4 occasionally paraphrased a discovered canonical tool name (for example `weather_current`) or omitted the current-weather mode. The gateway resolves a bounded set of unambiguous aliases, defaults an otherwise valid weather request to `current`, and returns a compact successful output with an explicit stop instruction. It never guesses between ambiguous tools or supplies confirmation.

Actual Apple Music playback was not performed during unattended validation. The required confirmation gate was verified; a user-confirmed live playback remains the final physical-action smoke test.
