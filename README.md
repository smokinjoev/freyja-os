# Freyja-OS

Freyja-OS is a locally controlled personal-agent platform.

## Current architecture

- Mars: Freyja Director and control plane
- Atlas: always-on infrastructure services and Signal connector
- Hera: primary complex local_reasoning provider through Tailscale; not an always-on control-plane host
- Iris: fast local inference tier; inference-focused
- Raspberry Pi: future edge automation node
- Additional computers: optional worker nodes

## Current phase

Current phase: Identity Service on top of the Director, Router, Memory,
Certification, Benchmark, Communications, and Family Calendar foundation.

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
  boundaries without requiring live accounts in tests.
- Director tools expose schedules, free/busy, event search, CRUD operations,
  ranked time finding, and conflict-aware event movement.
- Long-term preferences from memory can influence scheduling, but explicit user
  instructions remain higher priority.

## Communications

Signal is the preferred protected remote connector. Native iMessage remains an
Apple-native connector path. Both adapters enforce sender policy in their
gateways, map approved senders to memory principals, forward requests to
`/route`, and return sanitized responses.

### Email reminder monitor

Freyja can scan a Gmail inbox for explicit action requests with dates, save
deduplicated reminder candidates locally, and expose the pending review queue
through the read-only `email_reminder_candidates` Director tool. The monitor
opens IMAP in read-only mode and uses `BODY.PEEK[]`; it does not mark messages
read, send or delete mail, or create calendar events.

Configure the `GMAIL_INBOX_*` values in `.env`, using a dedicated Gmail app
password, then run one scan or keep the monitor running:

```bash
python3 scripts/run-gmail-reminder-monitor.py
python3 scripts/run-gmail-reminder-monitor.py --watch
```

Candidates remain `pending` until a later trusted workflow accepts or dismisses
them. The initial extractor intentionally requires both action language and an
explicit date to reduce false positives.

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

### Freyja 6 household messaging

Freyja 6 extends the protected messaging boundary to a five-agent household
roster: Freyja (family), Cloyd Gibbler (Joe), Benedict (Beth), Agent 44 (Liam),
and Agent Smith (bounded system operations). Each approved Signal or Discord
sender is bound to exactly one owner and agent; a sender cannot select or cross
into someone else's agent context. Jenna continues to route through Freyja
until her personal-agent identity is explicitly selected.

The optional Discord transport is disabled by default. It accepts only
allowlisted direct messages, rejects media, embeds, components, groups, and
duplicates, and sends only a terminal text response from Director. It uses a
dedicated connector token; its Discord bot token stays in the transport rather
than the Director. The legacy Iris parent-agent path is separately disabled by
default and follows the same private, text-only, final-only boundary.

For controlled, credential-free validation and operational enablement, see the
[five-agent Discord runbook](docs/discord/freyja-6.2-five-agent-runbook.md) and
[redacted acceptance evidence](docs/discord/freyja-6.2-acceptance-evidence.redacted.md).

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

## Rev 1 host roles

Mars is the Freyja Director and control-plane host. Atlas runs always-on
infrastructure services and the Signal connector. Hera currently provides the
strong local `local_reasoning` model for complex coding, debugging, planning,
architecture, and difficult tool-selection requests over Tailscale. Iris remains
the fast local inference tier for low-latency local work. Hera is not a core
always-on host, so Director routing must tolerate Hera being unavailable and use
configured fallback paths instead of fabricating an answer. OpenRouter fallback
requires a configured API key and approved model allowlist.

The Signal connector deployment uses
[`bbernhard/signal-cli-rest-api`](https://github.com/bbernhard/signal-cli-rest-api)
in `native` mode on Atlas: a transport adapter polls its receive endpoint,
normalizes supported messages, passes them to `SignalGateway`, forwards
authorized requests to the Director on Mars, and sends the resulting responses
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
