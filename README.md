# Freyja-OS

Freyja-OS is a locally controlled personal-agent platform.

Current locked release: **Freyja 6.1.0**. See the
[release record](docs/releases/freyja-6.1.0.md) for its scope and verification.
For development on either Iris or Vulcan, open `~/freyja-dev`. Both checkouts
track the same shared Git branch. See [cross-machine development](docs/operations/shared-development.md)
for sync commands and the separate, preserved runtime directories.

## Current architecture

- Atlas: stock Hermes multi-profile gateway, persistent agent memory, OpenWebUI,
  LibreChat, Home Assistant, and isolated chat workspaces.
- Vulcan: local model inference.
- Iris: Apple Calendar, shared Core MCP tools, managed OpenCode, and canonical source.
- OpenWebUI is the primary interface; LibreChat is the fallback. Hermes owns tool
  selection, identity, conversation state, and persistent memory in both interfaces.
- Five family agents: Freyja, Cloyd, Benedict, Agent 47, and JennaCide. Agent Smith
  provides maintenance with independent terminal access. The Neo pilot is retired.

See [the Hermes operating baseline](docs/HERMES_BASELINE.md) for current paths,
recovery, backups, and acceptance evidence. Earlier Director/OpenClaw architecture
descriptions below remain reference material for repository components, not the
active family-agent runtime.

## Current phase

Current phase: finalize the working Hermes family architecture with verified tools,
persistent memory, conversation continuity, and recoverable maintenance.

Every pull request runs the full test suite on Python 3.11-3.13 plus repository
hygiene checks that reject common credential signatures and tracked runtime
state.

## Identity Service

`freyja.identity` is the canonical source of people known to Freyja. It models
`Person`, `Identity`, `Alias`, and `Relationship`, then resolves raw platform
identifiers into people before downstream services act on them.

Identity data can remain on the deterministic development seed or load from a
versioned local SQLite store. Native Apple Contacts, private vCard, and JSON
imports support validation, duplicate detection, dry runs, and transactional
replacement. The native Mac bridge is deliberately small and reusable; it does
not require a separate MacAgent service. See
[`docs/IDENTITY_STORAGE.md`](docs/IDENTITY_STORAGE.md).
Legacy platform memory can be consolidated safely using the dry-run-first
[`identity-to-memory migration`](docs/IDENTITY_MEMORY_MIGRATION.md).
Private identity databases support checksummed backup, verification, and safe
restore workflows documented in [`docs/IDENTITY_BACKUP.md`](docs/IDENTITY_BACKUP.md).

- Signal and iMessage senders can resolve to a `Person` while preserving legacy
  allowlist syntax.
- Calendar members can be selected by person ID or alias; events attach to
  canonical person IDs while providers keep their own calendar IDs.
- Memory principals for known people use the stable family-member subject so
  preferences attach to a person instead of a raw phone number, email address,
  or account ID.
- Read-only Director tools expose identity resolution and relationship queries
  for certification and future router use.

## Personal Intelligence Services

Freyja services should integrate with the existing Director tool path instead
of becoming standalone apps. The first reference service is Family Calendar:

- `CalendarService` owns schedule reasoning.
- `CalendarProvider` adapters isolate calendar backends.
- `GoogleCalendarProvider` and `AppleCalendarProvider` preserve provider
  boundaries without requiring live accounts in tests. On Iris, the Apple
  provider can use EventKit through local Swift execution when
  `CALENDAR_DEFAULT_PROVIDER=apple` and `APPLE_CALENDAR_ENABLED=true`.
- Director tools expose schedules, free/busy, event search, CRUD operations,
  ranked time finding, and conflict-aware event movement.
- Calendar writes require a household principal, Director authorization, and
  explicit approval before execution.
- Long-term preferences from memory can influence scheduling, but explicit user
  instructions remain higher priority.

## Email and scheduled reminders

The Gmail inbox monitor produces reminder candidates without modifying messages.
Review or dismiss candidates through the owner's registered reminder tools; the
Signal digest leaves undisplayed candidates pending for the next notification.
Scheduled reminder creation, updates and cancellation require the configured
inbox owner. Optional exact-message junk actions are disabled by default.

Google Calendar is available through the opt-in live provider and
`scripts/google-calendar-oauth-setup.py`; Apple and in-memory providers remain
available. See [Director deployment](deploy/compose/director/README.md) for token
storage and the `gmail-reminders` profile. Source consolidation does not enable
these integrations or change any live account.

## Communications

Signal is the preferred protected remote connector. Native iMessage remains an
Apple-native connector path. Both adapters enforce sender policy in their
gateways, map approved senders to memory principals, forward requests to
`/route`, and return sanitized responses.

Allowed senders may be plain platform addresses for backward compatibility or
family aliases for multi-user support:

```text
SIGNAL_ALLOWED_SENDERS=joe=+15551234567,beth=+15557654321
IMESSAGE_ALLOWED_SENDERS=joe=joe@example.com,beth=+15557654321
```

For Signal, aliases also select the protected agent context: `joe` routes as
Cloyd Gibbler with `person:joe`, `beth` routes as Benedict with `person:beth`,
and `family` routes as Freyja with `person:family`. Signal-originated requests
are marked private before they reach Atlas so cloud routing is blocked by
default. Conversation IDs remain platform-specific and raw phone numbers are
not forwarded in Director headers.

## Certification CLI

Run the default smoke certification gauntlet with the default Ollama provider:

```bash
freyja-certify
```

The CLI writes timestamped Markdown and JSON reports to
`certification/reports/` by default, including per-category scores for core,
tools, routing, memory, vision, planning, and connector behavior. Use
`freyja-certify --help` for provider, model, router-mode, suite, difficulty,
benchmark, compare, and output directory options. See
[`certification/README.md`](certification/README.md) for suite details.

## Current host roles

Atlas is the Freyja Director and control-plane host. Atlas also runs always-on
infrastructure services and the Signal connector. Iris owns Apple-native
MacAgent capability, including native iMessage access, and keeps the fast local
7B inference tier hot for low-latency local work. Optional heavy inference nodes
sit behind Director policy; Director routing must tolerate those nodes being
unavailable and use configured fallback paths instead of fabricating an answer.
OpenRouter fallback requires a configured API key and approved model allowlist.

Open WebUI, OpenCode, and OpenCodex are canonical installed operator surfaces,
not optional experiments. They should be present, smoke-tested, and documented
as functioning on the Freyja machines that own them. For model access they may
point directly at Vulcan's private OpenAI-compatible endpoints; Atlas Director
policy still owns household authorization, memory, messaging, and tool
boundaries.

The Signal connector deployment uses
[`bbernhard/signal-cli-rest-api`](https://github.com/bbernhard/signal-cli-rest-api)
in `native` mode on Atlas: a transport adapter polls its receive endpoint,
normalizes supported messages, passes them to `SignalGateway`, forwards
authorized requests to the Atlas Director, and sends the resulting responses
through the REST wrapper. Transport code does not make authorization or
group-policy decisions. The gateway continues to enforce sender allowlists,
reject groups, and suppress duplicates.

Copy the repository `.env.example` to `.env` for local execution, fill in only
local values, and restrict it to the owner:

```bash
cp .env.example .env
chmod 600 .env
source .venv/bin/activate
python scripts/run-signal-connector.py
```

The Signal account must already be registered or linked in the REST wrapper.
First-time registration or linking is a deliberate operator action; follow the
wrapper's upstream instructions from a trusted Atlas session and never commit
the resulting account data or phone numbers.

For the Atlas Signal connector Compose layout, environment-file instructions,
private networking, and validation, see
[`deploy/compose/signal/README.md`](deploy/compose/signal/README.md). The Signal
REST API has no public port in that deployment and is reachable only on its
private Docker network.
