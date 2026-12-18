---
name: home-assistant-maintenance
description: Update, check, or recover Joe's Home Assistant Docker installation on Atlas, including consistent backups, Z-Wave and custom-integration compatibility, and post-update verification. Use for Home Assistant maintenance requests to Smith.
---

# Home Assistant maintenance

Run from Smith's Atlas host terminal, not his isolated coding container. Atlas is
`joe@100.119.235.114`; Home Assistant is at `http://100.119.235.114:8123/`.
This skill supports operator-requested maintenance. A request to update authorizes
the required backup, restart, and narrowly necessary compatibility updates. A
request to check does not authorize an update. Installing this skill does not
authorize scheduled or unattended upgrades. Preserve runtime-enforced approvals.

## Discover and baseline

Use the bundled read-only helper on Atlas:

```sh
python3 scripts/ha-status.py --latest
```

Resolve the script relative to this skill's directory. It reads existing service
credentials in memory and emits only a bounded health summary. It never pulls an
image, restarts a service, changes devices, or prints tokens. Exit 0 means the
status was collected, not that every integration is healthy. Exit 2 means an
inspection failed; do not treat partial evidence as a passed check.

Known deployment as of 2026-12-10 (rediscover before changing it):

- Standalone Docker container `homeassistant`, image
  `ghcr.io/home-assistant/home-assistant:stable`, host networking,
  `unless-stopped`, hostname `Atlas`.
- `/home/admin/ha-config` is mounted at `/config`. It contains configuration,
  `.storage`, the SQLite database and WAL, custom integrations, and secrets.
- Preserve ALL existing device mappings. They currently include `/dev/ttyACM0`,
  `/dev/ttyACM1`, and the ConBee stable serial alias. Do not substitute guessed
  devices or increase privileges.
- Companion `zwave-js-server`, image `ghcr.io/kpine/zwave-js-server:latest`, host
  networking, `/home/joe/zwavejs-server:/cache`, `/dev/ttyACM1:/dev/zwave`.
  Its environment includes Z-Wave security keys; preserve them without logging.
- Existing Home Assistant API token may be in the configured environment of
  `freyja3-agent-gateway-1`, `freyja5-gateway-1`, or
  `freyja-director-atlas-director-1`. The helper tries these without printing them.
  An operator-provided `HOME_ASSISTANT_ACCESS_TOKEN` takes precedence.

Capture the baseline helper output privately. Compare integration **entry IDs**,
not just domain counts: there may be both loaded and ignored entries for ZHA.
Also record frontend availability, current image IDs, container configuration,
recent logs, disk capacity, configured integrations and custom manifests. Keep
full inspect output and logs in a mode-0700 maintenance directory with mode-0600
files, never in chat. Do not infer a broken automation from an offline
`check_config` run alone: runtime triggers may require a loaded integration.

## Select and prepare the update

Check the current stable release and official release notes:

- https://www.home-assistant.io/common-tasks/container/
- https://www.home-assistant.io/blog/categories/release-notes/
- https://api.github.com/repos/home-assistant/core/releases/latest

Review breaking changes for every intervening monthly release and the integrations
actually configured. Check custom integration requirements and the Z-Wave server
API requirement. Do not hard-code today's version as future "latest". Pull the
selected official stable image, record its version label and immutable image ID,
and deploy that inspected ID so a moving tag cannot change the target mid-run.
If already current and no repair is requested, report that and stop without a restart.

Before stopping anything, prepare and validate the full replacement configuration
and a recovery procedure. Preserve mounts, device mappings, restart policy,
networking, hostname, custom environment, entrypoint/command overrides, resource
limits, and security options from live inspect. Compare environment/command with
the OLD image defaults to identify operator overrides; let the new image supply
its own defaults. Docker image JSON can omit `Cmd`; use `.get('Cmd')` rather than
assuming it exists. If Compose labels appear, use the actual compose definition
and update only the intended service. Do not use a generic minimal `docker run`
that silently drops deployed settings.

## Backup and replace

1. Prevent overlapping maintenance runs using a host-side lock. Create a unique
   private directory under `/home/joe/ha-update-backups/`; save inspect metadata,
   image IDs, baseline status and logs. Keep the old images available.
2. Tell the operator a brief outage is starting. Stop Home Assistant and wait for
   confirmed exit. Save the ENTIRE stopped `/config` tree, including hidden files
   and database sidecars, using `docker cp homeassistant:/config/. -` into a tar.
   Validate the archive can be read, has `.storage` and the expected configuration
   and database, and record its size and SHA-256. Detect external recorder databases
   and back those up separately before proceeding; `/config` alone is insufficient.
3. Copy the private backup to a verified second host/location and compare SHA-256.
   Do not assume an Atlas path is an off-host copy. If backup/copy/verification
   fails, restart the unchanged old container, report the failure, and stop.
4. Rename the stopped old container to a unique rollback name and set its restart
   policy to `no` so it cannot compete for radios after a reboot. Start the prepared
   replacement with the original name. Keep old container, image, and backups.
5. Poll readiness, allowing up to five minutes for migrations. Check API `version`,
   `state == RUNNING`, `safe_mode == false`, frontend HTTP success, and container
   restart count. Never run two HA instances against the same config or radios.

## Compatibility and acceptance

Run the helper again and compare with the saved baseline. Every previously loaded
entry must load again; investigate new `setup_error`, `setup_retry`, migration
failures, missing entries, or new `not_loaded` states. Ignored/discovered/disabled
entries can legitimately remain `not_loaded`. Compare `entity_availability` by ID
for missing entities and new `unknown`/`unavailable` states, without
switching lights, locks, alarms or other physical devices merely to test an update.
Review logs since this container start and the repairs list; HTTP 200 alone is not
acceptance.

Known examples from the 2026.12.2 update, not permanent target versions:

- Extended OpenAI Conversation 2.0.2 pinned `openai~=2.21.0`, conflicting with the
  bundled library. Maintainer release 2.0.3 supported `openai>=3.10.0` and restored
  all three configured entries. Prefer a compatible official integration release
  from https://github.com/jekalmin/extended_openai_conversation; never patch out
  dependency constraints or force incompatible pip packages. Back up the old
  component outside `custom_components`; validate downloaded paths and manifest
  before replacing it. Restart/reload and verify its entries actually load.
- Z-Wave server 3.10.1 lacked required API schema 52. The existing image publisher's
  3.13.0-15.34.0 image restored compatibility. If a server update is required, save
  its full inspect and image, stop it, archive `/cache`, preserve security keys and
  radio mapping, and replace only that container. Use the current publisher docs
  at https://github.com/kpine/zwave-js-server-docker. Reload the HA Z-Wave entry via
  `POST /api/config/config_entries/entry/{entry_id}/reload`, or allow its retry,
  then verify `loaded`. Do not reset or re-pair the controller.
- A repair about HTTP YAML remaining after migration is not a failed core upgrade;
  report it or inspect the migrated settings before a narrowly justified cleanup.

Permit one evidence-based compatibility repair per failing component, then
recheck. If previously working services still fail, or a safe compatible release
cannot be established, restore the known-good state and report the blocker rather
than repeatedly guessing. Stop if recovery itself fails and report exact state.

## Recovery

If replacement failed before HA could touch configuration, return the old container
to its original name/restart policy and start it. Once the new version has started,
assume migrations may have occurred: **changing the image back is not rollback**.
Stop the new containers first, preserve failed state in a separate directory,
restore the verified pre-update configuration/database (and Z-Wave cache/external
database if changed), then restore old names, image/configuration and restart
policies. Avoid merging migrated `.storage` into the old backup. Never overwrite a
running database. Verify the restored version and baseline integrations.

Finish with versions, compatibility changes, observed checks, unresolved repairs,
backup locations, and whether rollback was necessary. Remove temporary credential
files; retain private backups and rollback containers until explicitly cleaned up.

## Host configuration

The paths and container names above describe the existing Atlas deployment.
For another host, inspect its deployment first. The read-only helper accepts
`FREYJA_HA_CONTAINER` (default `homeassistant`) and
`FREYJA_HA_TOKEN_CONTAINERS` (comma-separated credential-source container names).
An explicit `HOME_ASSISTANT_ACCESS_TOKEN` takes precedence over discovery.
