# Updating OpenWebUI on Atlas

Run the production cutover from SSH in a persistent host session, independent
of OpenWebUI, Hermes chat cancellation, and the OpenWebUI Terminals service.
Smith may now initiate a production cutover from OpenWebUI using only the detached
`/home/joe/.local/bin/smith-openweb-update start` worker. Joe explicitly requested
this workflow on December 17. Never execute the cutover in the chat tool process.
See `/home/joe/hermes-family/openweb-update/workflow.md` for reporting and checks.

On December 2, 2026, Compose started recreating the model proxy, terminals,
and OpenWebUI. The old frontend shut down and sent a stop request to Hermes,
cancelling the active chat and interrupting the tool doing the deployment.
The replacement frontend remained in Created state. Restarting the existing
frontend and its dependencies restored 0.13.4 with the existing data volume.

## Before the maintenance window

- Record the running frontend container, exact image digest, Compose inputs,
  local patches, and mounts. Keep a restorable copy of the running container's
  writable-layer changes, excluding mounted data. An upstream image alone
  cannot restore patches applied to a running container.
- Take a private, restore-verified backup of the application data. Keep a
  coordinated database rollback point for the previous version.
- Stage the candidate on a different local-only port with a separate copy of
  the data. Never let two app versions migrate the same production database.
- Run the startup patch and check the Hermes feedback and context patches,
  login, existing chats, and a real Hermes reply and cancellation on staging.

## December 2 evening incident

At 17:53 ET Compose created a v0.13.5 successor under a temporary name and
stopped the v0.13.4 frontend. Smith reported a Docker name-allocation error.
Docker inspection confirmed the stopped v0.13.4 instance still owned the
production name, while the successor had never started. Smith's terminal
misidentified the stopped original as a disposable v0.13.5 orphan. At 18:03
ET Hermes recorded a five-minute approval timeout. The terminal then showed
repeated context compaction and no active deployment command. The Smith
session database records 46 model API calls and a host context-compression
timeout with no summary progress. Time spent waiting for each compression
attempt is unavailable from the retained records.

An independent Atlas SSH session verified a private pre-migration data backup,
renamed the stopped original for rollback, and assigned the production name
to the staged successor before starting it. The exact cause of the Docker
name-allocation error and the time spent in each earlier agent phase remain
unconfirmed.

### Production preflight

Run `./upgrade-preflight.sh` on Atlas before any Compose operation that
recreates the frontend. It checks for exactly one Compose-managed production
frontend, verifies both containers and data mounts, and reads both HTTP
versions. The preserved December 2 rollback container still carries the
production Compose labels, so it intentionally triggers this check. Before
the next cutover, archive its writable layer and record its configuration,
then retire that container after verifying the retained rollback artifacts.

If a cutover fails after the old process stops, inspect both container IDs
for their image digest, start time, mounts, and state. Preserve the old
production instance and verify the migration status before taking recovery
action. If a tool command fails or expires while production is down, report
the outage and stop the agent-driven deployment at that point. Keep the
rollback command and verification steps in the independent Atlas session.

## Cutover and rollback

- Announce a brief maintenance window and drain active chats. Leave Terminals
  and the model proxy running unless their versions must change.
- From the independent host session, recreate only the frontend with the
  tested Compose inputs. Wait for both Docker health and HTTP health, verify
  the expected version, and run a real reply through the frontend.
- On any failed check, stop the candidate and restore the saved frontend,
  configuration, and compatible database snapshot if migrations ran. Confirm
  HTTP health and a real reply before declaring recovery.
- Keep the rollback artifacts until the release is accepted. Do not treat a
  successful container creation as a successful deployment.
