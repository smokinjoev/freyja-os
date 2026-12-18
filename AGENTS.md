# Shared Freyja development

- Development home on Iris and Vulcan: `~/freyja-dev`.
- Shared repository: `smokinjoev/freyja-os`. During consolidation, use
  `codex/unify-freyja-20261217`; `main` remains the reviewed release baseline.
- Before editing, inspect `git status --short --branch`, fetch `origin`, and
  compare HEAD with its upstream. Fast-forward only when the checkout is clean.
- Preserve local edits. Never use reset/clean, force-push, or overwrite another
  host's work to synchronize. Resolve divergence on a new branch/worktree.
- Commit and publish completed work (`git publish`) before changing computers.
  On Vulcan this aliases `git push`; on Iris it uses the existing SSH publication
  relay described in shared-development.md. On the other host,
  run `git pull --ff-only` before starting. Uncommitted edits do not synchronize.
- Runtime directories are deployments, not development workspaces:
  Vulcan `/home/joe/freyja-os-consolidation`; Iris
  `/Users/freyja/freyja-os-canonical-staging` and
  `/Users/freyja/freyja-os-imessage-runtime`. Do not edit them as part of routine
  development. Deployment is a separate operation with health checks and rollback.
- Keep secrets, live databases, chat exports, and recovery archives outside Git.
- Validate with `python -m pytest`, `python -m compileall -q src connectors
  certification tests`, `python scripts/check_repository_hygiene.py`, and
  `git diff --check`. See `docs/operations/shared-development.md`.
