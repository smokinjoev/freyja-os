# Freyja 6.1.0

Freyja 6.1.0 is the locked baseline before the MCP tool-control-plane work.
The release preserves the consolidated Director, identity, memory, messaging,
calendar, household-agent, local-inference, portal, and bounded operations
capabilities currently tracked on `main`.

The final release slice adds:

- a read-only Codex runtime health capability;
- a low-latency local voice-conversation lane that escalates live-data and
  action requests to the full agent path;
- explicit package versioning at `6.1.0`; and
- local Codex worktree hygiene.

## Verification

- Focused Codex, voice, tool-registry, architecture, and Ollama tests:
  150 passed.
- Full Python 3.12 suite: 1,981 passed, 6 skipped, with two date-sensitive
  weather assertions failing because the run occurred within seven days of
  Christmas 2026. The implementation correctly treated that date as inside
  the provider's seven-day forecast window; those failures are unrelated to
  the release slice.
- Repository whitespace checks passed.

The annotated Git tag `v6.1.0` is the canonical source snapshot for this
release. Subsequent MCP gateway and tool-registry work should begin after this
tag.
