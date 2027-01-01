# Hermes family operating baseline

As of 2026-11-29, Hermes is the active agent runtime. Models provide inference;
Hermes manages identity, tools, conversations, compaction and persistent memory.
OpenWebUI and LibreChat are interfaces to the same profiles, not separate brains.

OpenWebUI now displays native Hermes tool/wait status and elapsed time, and its
Stop action cancels the backend admission. See the
[progress and cancellation operating note](operations/openweb-hermes-progress.md).
They retain their own chat lists; shared agent memory does not automatically mirror
every conversation into both interfaces.

## Deployment

Atlas runs `hermes-family.service` under Joe's user account. State lives at
`/home/joe/hermes-family/state`. Freyja is the default profile; named profiles are
`cloyd`, `benedict`, `agent47`, `jenna`, and `smith`. Their databases, memory files,
workspaces and credentials remain separate. Shared sourced facts live under
`/home/joe/hermes-family/shared`, mounted at `/family-memory` in chat sandboxes.

Hermes serves the authenticated API on tailnet address `100.119.235.114:8650`.
OpenWebUI is `https://atlas.tail3995b4.ts.net/`; LibreChat is
`http://100.119.235.114:3080/`. Vulcan supplies local Qwen inference with a pinned
65,536-token context. Compaction is enabled at 65% with a 40,000-token cap.
These settings describe the deployed model; do not substitute its advertised
maximum for the actual inference context.

Tools belong to Hermes: SearXNG search/photos, Home Assistant's MCP, Himalaya
email, Iris Core MCP calendar/coding services, sandbox terminal/files, and native
memory/history/skills. Local media uses the existing generator and shared static
delivery. `/static/neo/` is a retained media URL, not an active Neo runtime.

The five old OpenClaw gateways, old OpenClaw Smith and Neo pilot are disabled.
Their data and migration backups remain recoverable. Do not re-enable those
services as routine recovery. Existing LibreChat `agent_nexus_*` IDs preserve
history references; their providers now point to Hermes.

Live Hermes skills can improve during use. Preserve those files during maintenance;
the original provisioning scripts are migration artifacts, not templates to overwrite
working profiles. `prepare.py` refuses to overwrite already-provisioned profiles.

## Maintenance and permissions

Smith's independent terminal entry is:

```sh
ssh -t joe@100.119.235.114 /home/joe/.local/bin/smith
```

Smith's terminal runs on Atlas; other chat terminal workspaces are isolated Docker
containers. Iris hosts the canonical source at
`/Users/freyja/freyja-os-canonical-staging`. Do not treat a sandbox as either host.

Smith now has a persistent stock OpenTerminal coding environment, separate from
his maintenance host terminal. See [Smith coding access](SMITH_CODING.md) for the
`smith-code` and `smith-workspace` commands on Iris and Atlas.

See [household permissions](../ops/hermes/family/HOUSEHOLD-PERMISSIONS.md) and
[Smith's recovery runbook](../ops/hermes/family/maintenance-SKILL.md). Tool access
does not authorize unsolicited email, device changes or unattended jobs.

Run an on-demand Hermes backup on Atlas:

```sh
python3 /home/joe/hermes-family/backup.py
python3 /home/joe/hermes-family/backup_frontends.py
```

The backup uses SQLite's online backup API and checks integrity. Each database is
individually consistent; configuration/workspace files are a live snapshot. Backups
contain secrets and must remain private. The separate frontend backup checks SQLite
integrity, validates the Mongo archive with a restore dry run, and saves deployed
configuration, uploads, shared media and image digests. It excludes derived caches;
live files and different services are not one atomic snapshot. The original migration backup is
`/home/joe/hermes-family/backups/20261129-154012`.

To restore, stop Hermes, preserve the current state, restore the selected profile's
database to its original path (remove stale WAL/SHM only while stopped), restore
matching configuration/memory/workspace files and private credentials, then start
Hermes. Check all profile model endpoints, account-visible frontend models, chat,
and media. Reinstall excluded dependencies from the recorded versions if needed.
Do not unpack a backup over a running service or publish its credential files.

## Shared-source configuration

The imported operator scripts require `OPENWEBUI_USER_ID` for OpenWebUI and Smith
workspace operations, or `LIBRECHAT_USER_ID` for LibreChat probes. Set the existing
account ID in the environment of the process that runs the script, including inside
the container for container-run scripts. Missing or blank IDs fail before mutations;
there is no bundled account ID or personal-name fallback. The cutover script forwards
`OPENWEBUI_USER_ID` into its container. Existing signing keys and private connection
files are still required separately; keep all deployment values outside Git.

The shared acceptance records retain historical outcomes but replace private
conversation, session, and media identifiers with explicit `REDACTED_PRIVATE_*`
placeholders. These placeholders are not usable runtime values. Personal profile
facts are generalized. Original evidence and deployed scripts remain private; these
source edits do not update any running installation. Probe outputs may still contain
private runtime evidence and must not be copied into Git without sanitization.

## Acceptance

The migration verified all six identities through Joe's OpenWebUI account, profile
key isolation, imported historical recall through LibreChat, persisted databases
after a gateway restart, and Smith recovering a stopped OpenWebUI independently.
Historical Raspberry Pi references were recovered from chats; this does not establish
that the original missing Pi memory files were recovered.

The [finalization acceptance record](../ops/hermes/family/acceptance-final.json)
documents the live read-only household checks, media delivery, repaired archive
titles, and a 51-message synthetic transcript that crossed native compaction while
using tools. After a gateway restart, the agent recovered the earlier facts without
being sent the transcript again and executed a new calculation. LibreChat then
recalled a temporary memory written through OpenWebUI and a previously recorded
user-profile fact (personal details omitted). The synthetic memory marker was removed afterward.

Profile-fact synchronization was checked across all six user profiles and shared
notes; personal details remain private. No model routing changed during acceptance.
Neither API success nor Markdown output substitutes for inspecting the user's iPad
layout. Local-model response latency remains a practical constraint. No new
subscription or custom agent runtime was introduced.
