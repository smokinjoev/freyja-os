# Smith coding access

## Canonical coding paths

Use OpenCode for direct terminal coding and Hermes Smith with Pi for the
supervised coding loop. The latter uses the authenticated Smith MCP route
(`pi.start`, `pi.status`, `pi.feedback`, `pi.stop`). The standalone Core
HTTP endpoint does not execute Pi tools.

Iris OpenCode runs on port 4097. Atlas has its own OpenCode service on
127.0.0.1:4096 for `/home/joe/cloyd-services`. The Iris LaunchAgent forwards
127.0.0.1:14097 to that Atlas port for the `atlas-dashboard` alias. Atlas
Quick Code continues to use the separate Iris tunnel on port 4097.

The Atlas service uses its private `~/.local/state/freyja/opencode/server.env`
for authentication. The matching Iris credential is stored in the private
`~/.local/state/freyja/opencode/atlas-server-password` file and referenced by
the session registry. Keep both private. The port override and Iris forwarding
plist are in `deploy/systemd/user/freyja-opencode-atlas.service.d/` and
`deploy/launchagents/`. After installing the override on Atlas, run
`systemctl --user daemon-reload` and `systemctl --user enable --now
freyja-opencode-atlas.service`. Install and load the forwarding LaunchAgent
on Iris. Verify authenticated `atlas-dashboard` status and a bounded response.

The old Cloyd-Smith queue is historical. The family portal's Code Status link
opens `/agent-runs/hermes` for the current Smith checkpoints and Pi records.

Smith is the existing persistent Hermes profile on Atlas. OpenTerminal supplies
his coding environment; it does not run a second Smith agent or memory store.

On Iris or Atlas, run:

```sh
smith-code
```

This opens Smith interactively with his OpenTerminal coding skill preloaded.
Tell him what to build, inspect or test. `smith` remains the general-purpose
maintenance entry point for the same profile. On Iris these commands connect over
SSH to Atlas; they do not run an independent local Smith profile.

For a direct shell in the same coding workspace:

```sh
smith-workspace
```

For one command without entering an interactive shell:

```sh
smith-workspace run "python3 -c 'print(19 * 23)'"
smith-workspace status PROCESS_ID
```

From an iPad, click **Code with Agent Smith** on the
[family dashboard](https://atlas.tail3995b4.ts.net:9445/), or open the
[direct coding session](http://100.119.235.114:7682/smith-code/).
It starts Smith automatically; there is no shell command to remember.
The separate [Atlas terminal](http://100.119.235.114:7681/terminal/) remains available
for maintenance. In OpenWebUI, choose **Smith Coding** in the terminal picker
for the file browser and terminal panel. Smith can invoke the workspace through
his own Hermes tools regardless of whether that frontend panel is selected.

## Execution and persistence

The stock Terminals manager provisions the `smith-coding` user-scoped template for
Joe's existing OpenWebUI identity. The image is pinned by digest in
`/home/joe/hermes-family/smith-terminal-deployment.json`. Files under `/home/user`
persist in a dedicated Docker bind mount on Atlas (recorded by `docker inspect`;
currently under `/app/data/terminals/.terminals/`). The manager database uses its
existing `terminals-data` volume. Idle shutdown is off so
it cannot interrupt a long direct Docker shell session. CPU and memory limits are
2 CPUs and 4 GiB. No host project or Docker socket is mounted in this workspace.

The runtime uses stock [OpenTerminal](https://github.com/open-webui/open-terminal)
and the existing Terminals manager. The small CLI launchers are access helpers,
not a new agent framework.

Commands start under `/home/user`; use `cd /home/user/PROJECT && COMMAND` when
working on a project. The canonical Iris repository is not automatically mounted.
Smith keeps independent Atlas host access for deployment and recovery; native
host file tools do not access the coding container's filesystem.

The small `smith-workspace` launcher uses the stock REST execution API. It reads
the existing manager connection at execution time and never prints its credential.
The Iris launchers safely quote remote arguments. They need SSH/Tailscale access
to Atlas, independently of OpenWebUI or LibreChat availability.

Normal Smith manual approvals remain enabled. Shared metrics were declined when
the terminal first-run prompt appeared. No new model subscription was introduced.

The direct coding page is served by `freyja-smith-code-web.service`, bound to Atlas's
Tailscale address on port 7682. ttyd attaches to the persistent `smith-code` tmux
session, which starts `smith-code --cli` once and survives browser disconnects.
Reopening the Family Portal link reattaches to the same running conversation. The
web terminal remains independent of both chat apps. If Atlas reboots, the service
starts a new tmux session; tmux persistence covers browser closes and disconnects,
not host restarts.

## Pi coding workers and goal review

Smith's coding path uses a Pi worker on Iris with Vulcan's resident Qwen4 model.
The worker runs in the canonical repository and returns immediately with a job ID;
Smith stays available while it works. One Pi worker runs at a time so local coding
requests do not compete for the resident model.

For each task, Smith keeps the user's original goal and acceptance criteria, then:

1. Calls `pi.start` with the original goal, one bounded worker task, and the project directory.
2. Checks `pi.status` occasionally for state and recent output, avoiding rapid polling.
3. Reviews the worker's report and actual project changes against the original goal.
4. Calls `pi.feedback` with a precise correction or next step; Pi continues the same session.
5. Stops with `pi.stop` if the worker is stuck or unsafe, and reports the last verified result.

Worker state, session history, and logs live under
`~/.local/state/freyja/pi-workers/` on Iris. Each iteration has a 20 minute limit;
a goal can run for up to 12 iterations or four hours before Smith must report a
checkpoint. Qwen4 is pinned in the current Vulcan runtime; after a Vulcan restart
its resident status must be checked again. Smith's separate Hermes worker agents
remain available for non-coding delegation.

Smith records longer coding goals under
`/home/joe/hermes-family/state/profiles/smith/tasks/` so a fresh session can
continue from a checkpoint without carrying the whole chat transcript. Say
`Continue task <id>` to resume a goal. Smith should checkpoint near 60% context
usage and keep the current session intact until the checkpoint is saved.

## Backups and acceptance

Run on Atlas:

```sh
python3 /home/joe/hermes-family/backup_smith_workspace.py
python3 /home/joe/hermes-family/backup.py
python3 /home/joe/hermes-family/backup_frontends.py
```

The workspace backup preserves the manager database, persistent files, launchers
and image metadata. These backups contain private files and must stay private.

Acceptance exercised code creation and assertion execution from Iris, an interactive
workspace shell, persistence across worker restart, execution through Joe's
OpenWebUI terminal proxy, and Smith's interactive Hermes coding session. GUI layout
on the user's iPad was not visually inspected.
Smith also invoked the workspace successfully through an ordinary OpenWebUI chat.
See the [acceptance record](../ops/hermes/family/smith-coding-acceptance.json).

## Unified runtime (2026-12-25)

Hermes Smith is the sole coding supervisor. The Atlas hermes-family user service
starts at login/service startup; Smith's coding entry points use that profile.
Iris exposes pi.start/status/feedback/stop to Smith through authenticated Core
MCP. The worker executes in the canonical Iris checkout. Hermes task checkpoints
hold the goal and review; Pi state under ~/.local/state/freyja/pi-workers records
execution. The old Cloyd-Smith queue is retained for historical recovery.
The Iris Cloyd loop and Smith shepherd LaunchAgents and Atlas standalone Pi and
OpenClaw Smith user services are disabled. The shepherd's periodic monitoring
is therefore paused. Restore from the private smith-unify backups if needed.

## Cloyd handoff

Cloyd submits authorized coding goals through `smith.submit` and reads the
receipt with `smith.status`. The handoff invokes the existing Hermes Smith
profile on Atlas. Smith owns review and uses the Pi worker on Iris. The old
Cloyd-Smith LaunchAgent and queue remain retired. Handoff records live under
`~/.local/state/freyja/smith-handoffs/` on Iris. A completed handoff means
the Hermes turn returned; review its result for blockers and verification.
