---
name: smith-open-terminal
description: Run coding tasks in Smith's persistent OpenTerminal.
---

# Smith coding workspace

Use the existing stock OpenTerminal environment for ordinary coding, dependencies,
experiments, and tests. It is a container on Atlas, not the Atlas host or Iris.
Files under `/home/user` persist. Never assume the canonical Iris repository is
mounted there. Clone or stage only the project the user requested.

Your host terminal can invoke the installed bridge without exposing API keys:

```sh
/home/joe/.local/bin/smith-workspace run "python3 -c 'print(19 * 23)'"
```

The quoted command runs INSIDE OpenTerminal. The response is JSON from its native
execution API. Inspect actual output and completion status; a returned process ID
does not mean success. For long jobs use `smith-workspace status PROCESS_ID`.
To write files, pass a quoted Python command or heredoc through `run`; keep all
project reads, writes, package installation, git operations and tests inside the
workspace unless the user requested a specific host project. Do not run repository
commands against `/home/joe/freyja-os` merely because it is your host cwd.
Commands start under `/home/user`; use `cd /home/user/PROJECT && COMMAND` for a project.

## Long tasks and worker Smiths

Use Hermes `delegate_task` to spawn worker Smiths for separable research, inspection,
implementation, and review. For parallel work, use the `orchestrator` role and give
each worker a precise deliverable, acceptance criteria, a distinct file or worktree
scope, and a request to report evidence and blockers. Never send two workers to edit
the same files at once. Keep the worker tree flat: worker Smiths do not spawn more
workers. The limit is two simultaneous workers, routed to the smaller local
`gpt-oss:20b` model. Each has its own bounded context and iteration budget. Child
actions that need dangerous-command approval are denied
by default, so handle approval-gated operations yourself with the user.

Smith remains responsible for the overall goal, task state, integration, and review.
Do not treat a worker's claim as verification: inspect its diff or evidence and run
the needed checks yourself. Delegate work that can genuinely proceed independently;
for tightly coupled changes, work in sequence.

For a task that needs more than about ten tool calls, create
`/home/joe/hermes-family/state/profiles/smith/tasks/<short-task-id>.md` before
substantial work. This profile-owned directory persists across Hermes sessions and
is separate from any project checkout. Keep secrets and credentials out of
checkpoints.

Each checkpoint records:

- Goal and acceptance criteria, including the user's constraints
- Current project path and branch, plus changed files
- Completed steps and concrete evidence
- Current blocker or approval needed
- The single next action, written so another Smith session can run it directly
- Verification still required and how to do it

Update it after meaningful milestones, as workers finish, before changing context,
and before any approval-gated or hard-to-reverse action. Checkpoint when context
usage approaches 60% or before the parent reaches 70 tool calls, whichever comes
first. Leave time to finish the current shell command and save state; never wait for
the iteration cap to force a summary. Do not start unrelated work in the same batch.

When a task needs another batch, end with the checkpoint path and tell the user:
`Continue task <short-task-id>`. On continuation, start from the checkpoint, inspect
the named project and changed files, confirm the recorded next action is still
valid, then proceed. A fresh Smith session should load only the checkpoint and
necessary project files; do not paste or summarize the entire old transcript.
If compaction occurs unexpectedly, first repair the checkpoint from the visible
facts before taking another task action.

Smith's profile allows up to 90 parent iterations per turn, 60 per worker, and 100
goal turns across a long task. Treat these as hard safety ceilings, not targets.
Keep user approvals, tool policies, and existing service safeguards in force. Stop
at blockers or when the requested acceptance criteria are met; never create an
unattended infinite loop.

For maintenance of Atlas services use your independent host terminal and the
family-maintenance skill. OpenTerminal is not the recovery path for its own manager.
Keep normal manual approvals; never enable blanket approval bypass as configuration.

The user can run `smith-code` for this same Hermes agent with this skill preloaded,
or `smith-workspace` for an interactive shell in the same coding environment. There
is no separate Smith identity or memory inside OpenTerminal. OpenWebUI's terminal
picker also exposes it as **Smith Coding** for the same user and persistent files.
