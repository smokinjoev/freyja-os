# Vulcan MCP validation — 2026-12-21

## Observed result

- MCP initialized successfully through Atlas Open WebUI and advertised only `tools.search`, `tools.call`, and `tools.profile`.
- Catalog health reported 73 capabilities: 69 current Director tools, two Vulcan media tools, one bounded coding-status adapter, and scoped Atlas Home Memory.
- Cloyd/Qwen 4 selected the gateway for image generation, music generation, Apple Music, weather, coding status, and memory prompts. Ordinary chat returned a joke without a tool call.
- Initial ordinary-chat prompt size fell from approximately 2,875 tokens with the old eight bundles to 1,853 tokens after the single-gateway cutover. Tool-request initial prompts were approximately 1,850–2,500 tokens depending on cache state and injected discovery text.

## Backend checks

| Case | Result | Observed latency |
|---|---|---:|
| Image generation | Native Cloyd loop selected search/call and generated PNG | 25.321 s end to end |
| Music generation | Native Cloyd loop selected search/call and generated WAV | 92.169 s end to end |
| Weather | Native loop returned live Scranton Open-Meteo result | 19.997 s end to end |
| Coding status | Correctly reported 0 jobs and both real backend failures | 27.491 s end to end |
| Scoped memory | Correctly reported zero matching Home Memory records | 8.228 s end to end |
| Apple Music playback | Confirmed generated library track returned `playing` on Iris | 6.942 s end to end |
| Apple Music read | Authenticated Iris MacAgent returned `not_running` and empty track metadata | 6.000 s end to end |
| Missing tool | Explicit `tool_not_found`; no false backend execution claim | under 0.1 s |
| Ordinary chat | Correct answer; no tool call | 1.408 s model response |

Gateway process steady-state RSS was approximately 38–41 MiB during protocol tests, with `MemoryMax=256M` and zero service restarts. Media workers retain their existing serialized execution and 12 GiB service limit.

Repeated discovery and weather calls succeeded. A stopped/unreachable backend is returned as `backend_unavailable` or `backend_error` with elapsed time; stale cached catalog data may still be searched for up to 30 seconds, but execution failures are not described as successes.

An exhaustive exact-name discovery audit queried every live catalog entry: all 73 tools were returned as the first match for their canonical name. A second native Scranton weather request independently repeated the correct search/call sequence in 7.010 seconds. A native request for a nonexistent quantum-teleporter capability searched once, made no execution call, and accurately reported that no such tool exists in 6.527 seconds.

The authoritative tests used Open WebUI's saved-chat streaming pipeline and approved pending calls through the same resolve endpoint as the UI. Each tool turn exposed only the three gateway schemas (`contextBreakdown.tools` was 324 tokens). Observed input totals were 1,853 tokens for ordinary chat and 2,262–2,696 for tested tool turns, with most prompt tokens served from cache. The earlier compatibility-loop harness is retained for diagnostics but is not used as evidence for final-answer accuracy.

## LobeHub rollout — 2026-12-22

Atlas LobeHub 2.2.18 now has one agent-scoped `Freyja Vulcan Tools` connector
for Freyja, Cloyd, Benedict, Agent 47, and Jenna. A private, unexposed Atlas
proxy injects the existing identity-specific bearer credential, so LobeHub's
database contains connector URLs but no MCP bearer tokens. Each connector has
exactly three synced tools. `tools.call` is marked `needs_approval`; search and
profile are automatic.

Direct Streamable HTTP initialization, tool listing, and `tools.profile` calls
succeeded for all five routes. The returned gateway identities were `freyja`,
`cloyd-gibbler`, `benedict`, `agent-47`, and `jennacide`, and every route
reported the same validated 73-capability catalog.

## Model compatibility hardening

Qwen 4 occasionally paraphrased a discovered canonical tool name (for example `weather_current`) or omitted the current-weather mode. The gateway resolves a bounded set of unambiguous aliases, defaults an otherwise valid weather request to `current`, and returns a compact successful output with an explicit stop instruction. It never guesses between ambiguous tools or supplies confirmation.

After explicit user confirmation, MusicGen created a 15-second, 956,204-byte WAV named `Freyja Two Birds`. Iris imported it into its Music library, Cloyd selected `apple_music_play_query`, supplied `confirmed=true`, and MacAgent returned `player_state=playing` with track `Freyja Two Birds`. The controlled-write action took 1.205 seconds at the tool layer and 6.942 seconds end to end.

The initial read-only Apple probe exposed `macagent disabled` on Vulcan's Director even though Iris was healthy. The deployment now reuses the existing authenticated Iris credential through a mode-`0600` environment file and a reversible Director drop-in. A repeated native Cloyd call then selected `apple_music_current_track` and succeeded; no playback was started.

Iris's library was initially empty, so known commercial-title queries accurately returned no local-library match. The MacAgent playback contract now also accepts validated `https://music.apple.com` station URLs while rejecting other hosts. Its local-library path was proven with the generated clip above. The media API credential was rotated after validation and both media and gateway services were restarted successfully.
