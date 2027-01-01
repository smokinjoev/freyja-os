# Vulcan Idle Watchdog

`freyja-vulcan-idle-watchdog.service` is a separate, bounded desktop-load guard
running as Joe on Vulcan. It does not expand the existing observation-only Smith
shepherd's authority.

Every 30 seconds it checks both Ollama catalogs (11434 and 11436), discovers their
local llama-server ports, and reads every runner's `/slots` status. Missing health
data, mismatched runner counts, or active inference block all new CPU caps.
Models remaining loaded are not considered busy. All grace periods restart when
the watchdog restarts, or when activity becomes busy or unknown.

After five minutes of observed idle model activity, it can limit only:

| Process and dedicated user unit | Sustained CPU trigger | Runtime CPU cap |
| --- | --- | --- |
| `/usr/bin/gnome-keyring-daemon`, `gnome-keyring-daemon.service` | 60% of one core for two minutes | 20% of one core |
| `/snap/snap-store/<revision>/bin/snap-store`, `snap.snap-store.*.scope` | 15% of one core for two minutes | 10% of one core |

Executable path, owner, dedicated cgroup, process start time, and model activity
are rechecked before action. A tighter existing quota is never raised. Caps are
runtime-only systemd properties; they remain in effect when inference resumes.
They affect only these desktop components, not model services, and can make the
keyring or software-store UI slower. No processes are killed, keyrings restarted,
credentials changed, models unloaded, jobs resumed, fan curves changed, or GPU
resets attempted. Keeping the models hot remains the policy.

GPU load at least 90% and reported power at least 35W for five idle minutes
sets `idle_gpu_alert` in the status file and logs a transition to the journal.
This is a local diagnostic alert, not a push notification or automatic GPU repair.
CPU caps cannot guarantee that unexplained GPU load or firmware fan behavior stops.
Active inference temperatures are observed but never trigger automatic interruption.

## Operations

Installed script: `~/.local/lib/freyja/vulcan-idle-watchdog.py`.
Unit source: `deploy/systemd/user/freyja-vulcan-idle-watchdog.service`.

```sh
systemctl --user status freyja-vulcan-idle-watchdog.service
journalctl --user -u freyja-vulcan-idle-watchdog.service --since today
cat ~/.local/state/freyja/vulcan-idle-watchdog.json
```

The status JSON is replaced atomically every poll. The journal records activity
transitions, caps, failures, and sustained idle-GPU alerts without storing prompts.
The watchdog itself has a 5%-of-one-core CPU cap and 96MB memory limit.

To disable it (existing runtime caps remain until explicitly restored):

```sh
systemctl --user disable --now freyja-vulcan-idle-watchdog.service
systemctl --user set-property --runtime gnome-keyring-daemon.service CPUQuota=infinity
```

For a capped Snap Store scope, use the exact unit name recorded in the journal
with the same `set-property --runtime ... CPUQuota=infinity` command. Do not
broaden this guard's allowlist to Ollama, model runners, or coding workers.

## Verification

`tests/test_vulcan_idle_watchdog.py` covers sustained versus transient load,
busy/unknown protection, restart grace, PID reuse, immediate activity revalidation,
exact process allowlisting, quota verification, dry run, and idle-GPU alerts.
Live deployment testing also checks systemd quota delegation with a disposable
sleep service. Actual cooling must be measured separately from successful caps.

### Deployment Check: 2026-10-07

- 24 focused tests passed (including the existing Smith shepherd tests).
- User service enabled and restarted successfully; Joe's user manager has linger
  enabled. The watchdog's own 5% CPU and 96MB limits were verified.
- A disposable sleep service accepted a runtime 20% CPU quota; that service was
  stopped after verification. No production component was capped for this test.
- Live inference returned `busy` with no actions, transitioned to `idle`, and
  returned to `busy` when another request arrived before the five-minute window.
- Both models remained resident at 16K/64K. A watchdog restart reset the grace
  period without touching either model service.
- Automatic production capping and resulting cooling were not yet verified:
  real requests interrupted the required quiet window. Idle GPU utilization was
  still reported as 100%; this guard does not automatically reset that device.

### Completed 15-Minute Soak: 2026-10-07

Recorded 91 samples at ten-second intervals, 18:47:21-19:02:21 America/New_York.
Evidence is in `logs/vulcan-fan-soak-20261007/`: `samples.jsonl`, `summary.json`,
and the collector/summary scripts. No test inference was generated.

The fan-cycle heat source was a recurring **Monitor OpenCode** automation in
Iris's local Open WebUI container, not a Smith coding task. Every five minutes
it asked `agent/cloyd-gibbler` to inspect Agent Runs. Its multi-turn requests went
through Iris's model proxy to Vulcan's Msty Nexus and the 27B Ollama runner.
Socket ownership, proxy logs, automation run times, and inference timestamps
correlated. Agent Runs had no running/queued jobs and no OpenCode sessions;
one old job remained `needs_attention` and was not executing.

With Joe's explicit approval, only that automation was paused at 18:52:17 via
Open WebUI's authenticated update API. Its ID is
`04b0873b-450b-4154-b54f-b75da1ea8c46`. Prompt, schedule, and run history were
preserved. The pre-pause record is backed up inside that container at
`/app/backend/data/opencode-monitor-before-pause-20261007.json`.
Atlas had no second active OpenCode monitor. Unrelated automations were untouched.

Results:

| Measurement | Before intervention | Final three minutes |
| --- | --- | --- |
| Inference heat spikes | CPU/GPU reached about 98 C; power peaked at 152 W | No new inference after pause |
| Idle CPU temperature, median | 61.4 C | 50.4 C |
| Idle GPU temperature, median | 58 C | 49 C |
| Reported power, median | 47.1 W | 33.0 W |
| Keyring CPU, median (% of one core) | 99.9% | 20.0% |
| Snap Store CPU, median (% of one core) | 20.6% | 9.5% |

At 18:56:19, after 302 seconds of observed idle time, the watchdog automatically
applied and verified both production CPU caps. No model activity samples were
unknown. Active inference was protected earlier in the same trace. Both runner
PIDs remained unchanged, both models remained resident at 16K/64K, and the
watchdog had no restart failures. No GPU reset, model unload, or job termination
was performed.

There were zero busy samples or logged chat-completion requests in the 603.5
seconds after the approved pause, spanning two scheduled monitor boundaries.
The final sample was CPU 49.5 C, GPU 48 C, and reported power 32.0 W.
GPU busy percentage continued to report 100% despite idle slots and cooling;
it must not be treated alone as evidence of a stuck model. Fan RPM is unavailable,
so acoustic/fan-speed improvement was not independently measured.

The monitor remains paused. Do not automatically re-enable it as part of an
idle recovery. Any replacement should poll the ledger without model inference
and notify on meaningful job-state transitions, not periodic heartbeat changes.
