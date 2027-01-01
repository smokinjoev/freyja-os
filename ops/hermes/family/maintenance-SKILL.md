---
name: family-maintenance
description: Maintain the Atlas family AI services, including OpenWebUI and LibreChat updates, recovery, backups, and health checks. Use Smith's independent terminal for frontend restarts and updates.
---

# Family maintenance

Smith's independent entry point is `/home/joe/.local/bin/smith` on Atlas. From another computer:

```sh
ssh -t joe@100.119.235.114 /home/joe/.local/bin/smith
```

Hermes runs independently of both chat frontends. Its unit is `hermes-family.service`, with state at `/home/joe/hermes-family/state`. Freyja uses the default profile; Cloyd, Benedict, Agent 47, Jenna, and Smith have named profiles. Preserve their state databases, memory files, and workspaces.

## Correct hosts

- Atlas, `100.119.235.114`: OpenWebUI, LibreChat, Hermes, Home Assistant, and the chat Docker workspaces.
- Vulcan, `100.94.80.21`: local inference.
- Iris, `100.115.228.56`: Apple Calendar and managed OpenCode. Canonical source is `/Users/freyja/freyja-os-canonical-staging`; `/Users/freyja/freyja-os` is runtime data.

Do not infer application location from the location of a tool server. Do not inspect an old coding transcript as a substitute for current host evidence.

## Install Tether on Iris

Freyja can use `app.preview` with `{"app":"tether"}` through the Core gateway.
Show the operator the returned version, destination, digest and plan ID.
The operator approves the plan in an interactive Iris terminal:

```sh
cd /Users/freyja/freyja-os-canonical-staging
PYTHONPATH=src .venv/bin/python -m freyja.app_installer approve PLAN_ID
```

After approval, call `app.install` with `{"plan_id":"PLAN_ID"}`. Plans expire
after one hour. The installer verifies the downloaded digest, code signature
and macOS assessment, installs to /Applications/Open WebUI Tether.app, and launches it.
It does not replace an existing app or request administrator credentials.
Report failures to the operator; do not bypass verification or use a shell
to approve on the operator's behalf.

## OpenWebUI

- Container: `freyja-open-webui-atlas-open-webui-1`.
- Normal address: `https://atlas.tail3995b4.ts.net/` through OpenWebUI sign-in.
- Port 3001 is bound to Atlas localhost; use it only from Atlas.
- Compose directory: `/home/joe/freyja-os/deploy/compose/open-webui`.
- Compose files: `compose.yaml` and `neo-media.override.json`. The override preserves the deployed image, environment, and startup command. Its legacy filename does not mean Neo is still active.
- `.env` and the override contain credentials. Never print them into chat or tool logs.
- Data is in the container's `/app/backend/data` volume. Make a consistent SQLite backup before an upgrade; copying a live SQLite file without its WAL is not a backup.
- The override pins the image digest. Pulling a newer image alone will not update that pin. Preserve all unrelated environment settings, mounts, port 3001, and model connections when updating the image.

Check the actual installed version and official release information before selecting an upgrade. Back up the compose files and data, record the running image digest, and review compatibility notes. Apply an update to the OpenWebUI service only; do not recreate the Hermes gateway or unrelated services.

After a change, verify `/health`, `/api/version`, and the model list visible to Joe. The six expected Hermes ids are `freyja`, `cloyd`, `benedict`, `agent47`, `jenna`, and `smith`. An administrator service-key check alone does not prove account visibility. Verify an actual chat and an image URL when changes affect those functions.

## LibreChat

- Container: `LibreChat`.
- Normal address: `http://100.119.235.114:3080/`.
- Compose/config directory: `/home/joe/librechat`.
- Preserve `.env`, `librechat.yaml`, MongoDB, uploads, and images.
- Existing family agent ids intentionally retain `agent_nexus_*` identifiers so previous chats keep their references. Their providers are now Hermes endpoints; those ids do not indicate active Nexus agent runtimes.

For updates or restarts, work from Smith's independent terminal. A browser connection can disappear while its own frontend is being restarted. Keep a recovery path and check the resulting service rather than assuming a submitted command completed.

## Shared media and retirement

Both frontends serve generated files using `/static/neo/` from `/home/joe/librechat/images/neo`. This is a shared legacy asset path, not an active agent. Publish only requested images/audio there, never credentials or private household records.

The old five OpenClaw gateways, the old OpenClaw Smith runtime, and `hermes-neo-pilot.service` are retired and disabled. Do not re-enable them as a routine recovery step. Migration backups are under `/home/joe/hermes-family/backups`.

Do not enable unattended maintenance, schedule upgrades, send messages, or change household devices unless the operator asks for those actions.
