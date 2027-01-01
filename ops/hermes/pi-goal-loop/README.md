# Hermes + PI goal loop

This adds a persistent, steerable PI coding-worker surface to Hermes. Hermes remains the supervisor: it keeps the user's original goal, decomposes work, reads worker activity and handoffs, checks them against that goal, and redirects or stops workers. PI remains the coding runtime.

The bridge uses PI's JSONL RPC mode. Worker state is recorded in SQLite; each PI session's output is appended to a per-worker event log, and a named pipe keeps the worker steerable if Hermes restarts. One worker is allowed per workspace at a time, and a global worker cap prevents unbounded fan-out.

## Files

- `server.py` — stdio MCP server exposing preflight, spawn, status, steer, stop, and list tools.
- `SKILL.md` — Hermes supervisory procedure for goal retention, progress review, redirection, stall handling, and evidence-based completion.
- `models.example.json` — PI custom OpenAI-compatible provider example for Atlas Qwen4.
- `hermes-config.example.yaml` — Hermes MCP and skill discovery settings.

## Configure PI

Create a dedicated PI config directory at `~/.local/share/hermes-pi-goal-loop/pi-config` and copy `models.example.json` there as `models.json`. This keeps the goal-loop worker config separate from PI's protected global config. The example uses Atlas's Qwen4 endpoint and the placeholder key `ollama` used by its local-compatible service. If that endpoint requires different credentials, use the configured local credential method rather than committing secrets.

The MCP server's `pi_worker_preflight` checks the PI executable, model configuration, and target workspace before spawn. A configured model ID is not proof that inference or tool calls are working; run a short PI coding task and verify its report before relying on the worker.

## Configure Hermes

Merge `hermes-config.example.yaml` into `~/.hermes/config.yaml`. Keep existing settings and append the skill directory to `skills.external_dirs`. The example uses this checkout's absolute path; adjust it if the folder moves. Restart the Hermes CLI or gateway to load the MCP server and skill.

After startup, confirm `pi_worker_preflight` is visible and reports ready. Give Hermes a small disposable coding task, watch it call `pi_worker_status`, then confirm it can send a follow-up through `pi_worker_steer` and stop the worker. Do not point it at production repositories until the end-to-end handoff is confirmed.

## Operational behavior

- Workers use separate workspaces. For parallel writers, create separate Git worktrees from the intended source revision and pass each worktree path.
- Worker output is stored at `~/.local/share/hermes-pi-goal-loop/workers/<worker-id>/events.jsonl`; session files are stored beside it.
- Default limits: three workers, 30 minutes per worker, and a two-minute no-output stall threshold. Environment variables can adjust these limits.
- A stalled or timed-out worker is surfaced to Hermes. Timeouts stop the worker; repeated identical tool calls are explicitly reported so Hermes redirects or stops rather than retrying the same action.
- The bridge does not merge worktrees, commit changes, or claim that tests passed. Hermes must review and integrate changes against the original goal.

## Current machine findings

On this machine PI recognizes the model configuration shape, and Atlas's `/v1/models` endpoint lists `qwen4:35b-a3b-q4_K_M`. A real generation request to that endpoint did not return within five seconds during setup, so Qwen4 tool use is not yet verified. The existing `~/.pi/agent/models.json` is not readable from this session, so the example is provided without overwriting PI's existing configuration.
