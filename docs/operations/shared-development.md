# One Freyja source on Iris and Vulcan

## Development

Open `~/freyja-dev` on either computer. These are separate Git working copies of
`smokinjoev/freyja-os`, tracking `codex/unify-freyja-20261217`. They share committed
source; Git does not synchronize unsaved or uncommitted changes. Vulcan's path is
an alias to `/home/joe/.codex/worktrees/unify-freyja/freyja-os`.

Before work, use `git status --short --branch`, then `git pull --ff-only` when the
checkout is clean. After validating work, commit and `git publish` before switching
computers. If either copy is dirty or histories diverge, preserve the changes and
resolve them explicitly. Do not force-push or reset a host to match the other.

The consolidation branch collects Iris and Vulcan changes for review. `main`
remains the release baseline until that review is complete. After promotion,
move both development copies to `main` together. Publishing source is separate
from deploying it.

## Running services

| Host | Preserved runtime source | Purpose |
| --- | --- | --- |
| Vulcan | `/home/joe/freyja-os-consolidation` | Paralegal Director |
| Iris | `/Users/freyja/freyja-os-canonical-staging` | Director, Core, MacAgent, workers and connectors |
| Iris | `/Users/freyja/freyja-os-imessage-runtime` | Managed iMessage runtime |

The December 17 consolidation does not move these directories, modify service
configuration, copy development environments into them, or restart services.
Their overlays remain preserved until a separately validated deployment. Iris's
`~/freyja/hub` is a LobeHub pilot deployment, not another source repository.
Vulcan's old `~/freyja-os` is a legacy development checkout; use `~/freyja-dev`.

## Recovery and provenance

Private backups are under `~/freyja-consolidation-backups/20261217` on each host.
Each Git snapshot includes HEAD, status, a binary patch, an index patch, a tar
archive of changed/untracked files, SHA-256 file hashes, and a Git history bundle.
Ignored paths were inventoried; credentials, databases and environments stay in
place and are not copied into the new checkout. Iris's canonical snapshot is also
copied to Vulcan. Historical Iris checkouts and modified Vulcan promotion
worktrees were backed up in place. Nothing was deleted.

The canonical baseline was `0c607f5`. Iris supplied the current Hermes operating
notes, dashboard, worker supervision, tool routing and streaming changes. Vulcan
supplied Codex health and voice tests; shared voice changes were deduplicated.
Legacy Vulcan work was snapshotted at `06431c2`, then another session committed
it as `cfd09a5` during this audit. That history was backed up again. Its unique
calendar and reminder safeguards are integrated selectively into the newer source.

Older Discord parent-agent contracts, outdated root-level staging copies, backup
databases, and historical deployment archives remain recoverable in the private
snapshots; they are not substituted for newer implementations. The original
legacy lockfile is preserved in history; any new lockfile must resolve the
combined manifest. Existing host configuration and runtime data are not Git
source and must not be synchronized between machines.

## Validation and deployment

Run the repository test suite and hygiene checks before sharing a change.
Integration fixes include streaming compatibility, tool-call fingerprints,
voice action classification, and updated supervision/tool-policy boundaries.
No live message sending, calendar writes or maintenance scripts are part of
source validation. A future deployment must inventory new local changes first,
retain a rollback snapshot, update one service at a time, and verify health plus
iMessage manifest consistency before proceeding.

The optional Hermes feedback adapter tests use `pip install -e ".[hermes]"`
and `python -m pytest ops/hermes/family/test_hermes_feedback.py`; they run against
a local mock server, not the household deployment.

For tests on macOS over noninteractive SSH, include Homebrew in PATH
(`PATH=/opt/homebrew/bin:$PATH`) so the browser-game verifier can find Node.
Use the development checkout's own `.venv`; do not install into a service environment.

## Publishing from either computer

`git publish` is configured locally in both development checkouts. On Vulcan it
is an alias for `git push`. Iris's noninteractive GitHub keychain credential is
unavailable; its alias runs `.venv/bin/python scripts/publish-development.py`.
That command uses existing SSH access to Vulcan, fetches the committed Iris
branch into a remote-tracking ref, verifies the exact commit, and performs a
normal GitHub push through Vulcan's existing access. No credentials are copied.
It refuses dirty checkouts and release branches, and never force-pushes or
changes Vulcan's working files. Vulcan must be reachable. After publishing from
Iris, run `git pull --ff-only` on Vulcan before editing there. Direct authenticated
GitHub publishing can replace the relay later without changing repository history.

## Consolidation validation (December 17, 2026)

The combined application suite passed on Linux/Python 3.13 (2,077 passed, six
skipped) and macOS/Python 3.12 (2,082 passed, one skipped). Four additional relay
unit tests passed on Linux. The optional Hermes adapter suite passed four tests
on each host; one OpenWebUI compaction integration test requires its deployment
package and was skipped. Compilation, repository hygiene, whitespace and lock
consistency checks passed. Service PIDs stayed unchanged and the three checked
Director/OpenAI health endpoints returned HTTP 200/healthy. The live source
snapshots still matched their original hashes. These checks establish source
consolidation and service preservation, not deployment of the new branch.
