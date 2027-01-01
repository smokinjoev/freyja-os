---
name: pi-goal-loop
description: Run goal-directed coding work with Hermes supervising persistent PI coding workers, reviewing their progress against the user's original goal, and steering or stopping them when needed.
---

# Hermes supervisor with PI coding workers

Use the `pi_goal_loop` MCP tools whenever a coding task benefits from delegation or continued work across feedback turns.

## Keep the original goal in control

1. Restate the user's goal internally as a short, stable acceptance statement. Preserve it verbatim in every `pi_worker_spawn` call. Do not replace it with a worker's proposed interpretation.
2. Generate one short `goal_id` and reuse it for every worker and follow-up belonging to that request so their reports stay grouped.
3. Inspect the requested workspace and its `AGENTS.md`/project instructions before delegating. If the path is unclear, locate the project from the current request and recent context. Never silently fall back to an unrelated current directory.
4. Call `pi_worker_preflight` before any worker starts. If preflight is blocked, explain the exact missing runtime, provider, model, or workspace capability. Do not retry the same failing preflight in a loop.
5. Break work into small, non-overlapping tasks. Use separate worktrees for concurrent coding workers; do not run two writers in one checkout. Keep concurrency at or below the tool-reported cap.
6. Start PI workers with `pi_worker_spawn`, assigning each a task that advances the preserved goal and stating concrete evidence they must return.

## Supervise, compare, redirect

7. Poll `pi_worker_status` about every 30 seconds while workers run. Read the original goal, assigned task, recent tool activity, repeated-call warning, and latest report on every poll.
8. Compare evidence with the original goal and acceptance criteria. A worker saying “done” is not evidence by itself. Inspect its changed files and actual command/check results through the worker report or repository tools.
9. If progress is off-goal, missing evidence, or based on a mistaken assumption, send a short corrective direction with `pi_worker_steer`. State what the worker observed, what the goal requires, and the next bounded action.
10. If status is `stalled`, `timed_out`, or reports repeated identical tool calls, do not repeat the same instruction. Steer once with a different concrete approach if recovery is plausible; otherwise stop it with `pi_worker_stop`, preserve its report, and surface the blocker.
11. When a worker is `awaiting_supervisor`, review its report and either steer it to the next bounded task or stop it. Do not leave an idle worker running without a next action.
12. Limit recovery attempts to two materially different directions per blocker. If both fail, stop and state the blocker with the evidence needed to unblock it.

## Close against evidence

13. After implementation, request or perform an independent verification pass against each acceptance criterion. Report checks that actually ran and their results. Do not claim a check ran if only a worker proposed it.
14. Stop every remaining worker before concluding. Summarize the original goal, concrete changes, verification evidence, and unresolved gaps. Mark the task complete only when the acceptance criteria are met.

## PI worker tool use

- `pi_worker_preflight(workspace)` checks that PI and its configured provider/model are available.
- `pi_worker_spawn(original_goal, task, workspace, goal_id, timeout_seconds)` starts one durable PI RPC worker.
- `pi_worker_status(worker_id)` returns lifecycle, recent tool activity, and the last report.
- `pi_worker_steer(worker_id, guidance)` injects a direction while busy or sends a follow-up after a report.
- `pi_worker_stop(worker_id, reason)` stops an unproductive or completed worker.
- `pi_worker_list(goal_id)` lists live and recent workers.
