# OpenWebUI Hermes progress and Stop

Installed 2026-11-30 for the existing six Hermes connections. No additional proxy
or agent runtime is used. Hermes's tools, memory, approvals and inference routing
are unchanged.

## Problem

OpenWebUI ignored Hermes's custom `hermes.tool.progress`, `hermes.status` and
`approval.request` SSE events. A silent model/tool wait therefore looked frozen.
Closing the HTTP viewer also did not cancel Hermes's durable canonical admission:
its observer deliberately detaches while the work continues. Repeated attempts
could queue behind that abandoned work and occupy the shared local model slot.

## Fix

The OpenWebUI compatibility helper:

- Translates tool lifecycle events into native chat status events.
- Shows elapsed waiting time at roughly ten-second intervals, with native run
  polling to distinguish a queued admission and an approval wait.
- Does not display command arguments, private tool output or credentials in status.
- Gives each HTTP request a stable Idempotency-Key for its own retries. A separate
  request, including a fresh user retry, receives a new identity.
- On Stop/stream cancellation, posts to Hermes's authenticated native
  `/v1/runs/{request_id}/stop` before releasing the upstream connection. The native
  auth/profile namespace and Idempotency-Key identify the exact admission.
- Preserves ordinary answer chunks and marks a normal `[DONE]` response finished.

An approval status is not approval. The helper never approves a blocked command.
If the action needs an interactive approval, stop it and explicitly request the
action through Smith's terminal, where the normal prompt can be reviewed.

## Deployment and rollback

Source is under `ops/hermes/family/hermes_feedback.py` and
`patch_openweb_feedback.py`. Atlas keeps the runtime copies at
`/home/joe/hermes-family/openweb-feedback`, mounted into OpenWebUI at
`/app/patches/hermes-feedback` on recreation. The existing private
`neo-media.override.json` runs the idempotent patch before normal startup.
All unrelated compose fields and existing cancellation cleanup are preserved.

The patch hooks `routers/openai.py` and `utils/session_pool.py`. It refuses to patch
ambiguous or changed anchors. Re-check those anchors when upgrading OpenWebUI.
The original override and source files were backed up under
`/home/joe/hermes-family/backups/openweb-feedback-20261130T161718Z`.
To roll back, restore that override and the two original container files, remove
the helper startup prefix/mount, and restart OpenWebUI. Preserve current data first.

The frontend backup script includes the helper directory as well as deployment
configuration and databases. No credentials are stored in the helper's source.

## Acceptance

Three native-environment tests cover separate progress/answer frames, exact
profile/request cancellation over HTTP, and per-request retry identity.

A real Joe-account chat called `[Acceptance] Hermes progress and Stop` showed
`Starting request` and `Waiting for the model · 11s elapsed` in persisted chat
status history. The ordinary OpenWebUI Stop endpoint removed its task; the matching
Hermes admission settled as `terminal` with outcome `interrupted`, leaving no queued
copy of the probe. Chat id: `REDACTED_PRIVATE_CONVERSATION_ID`.

A separate direct Ollama check returned `OK` in 0.77 seconds with no tool context,
confirming the inference engine was not crashed. That does not establish equivalent
latency for long conversations and multi-tool tasks. The local model still has a
shared execution slot; this change makes waiting visible and controllable.

## Context accounting correction — 2026-12-02

Hermes final usage sums model calls across its internal tool loop. OpenWebUI had
mistaken those billing totals for one context window (one Cloyd reply reported
571,218 input tokens although the runtime window is 65,536). The compatibility
helper now marks Hermes usage `hermes_aggregate`; context estimation ignores that
aggregate and estimates the actual transcript. Every original billing count stays
intact. Sixteen completed Hermes reply records were labelled through native chat
updates after a verified SQLite backup; no messages or summaries were removed.

Cloyd's named model now has a 32,000-token frontend transcript budget, reserving
space for Hermes system/tool context. Native Hermes compression remains at 40,000
and the real Ollama window remains 65,536. The displayed context budget now honors
the same named-model override as request processing. No inference restart or model
change was required. The startup patch also updates `utils/context_compaction.py`;
review that additional anchor when upgrading OpenWebUI.

Four native-environment tests pass, including aggregate billing preservation and
transcript estimation while ordinary non-Hermes usage retains its prior behavior.
Pre-change source/config backups: `openweb-feedback-before-context-20261202` and
`openweb-feedback-20261202T124436Z` under the Hermes backups directory. The database
snapshot is `before-context-accounting-1796215461.db` in the private OpenWeb volume
backup directory. Genuine long conversations can still require compaction.

After reload, the actual Cloyd chat `REDACTED_PRIVATE_CONVERSATION_ID`
reports an estimated 8,920 tokens / 32,000 (28%). All six stored usage records are
marked, including the unchanged 571,218-input-token billing total. OpenWebUI's
container is healthy and the user-scoped Hermes service is active. A fresh private
frontend backup passed SQLite integrity and Mongo restore dry-run checks at
`frontends-20261202T124539769458Z`.
Live Cloyd request through OpenWebUI subsequently returned `READY` with final usage
and `hermes_aggregate: true`, verifying the marker survives the real frontend path.
