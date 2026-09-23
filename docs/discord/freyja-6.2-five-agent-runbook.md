# Freyja 6.2: five-agent Signal and Discord paths

## Roster and routing

Freyja 6.2 is standalone: it uses the registered household-agent identities and
does not require OpenWeb memory scoping. Each approved sender reaches exactly
one agent on both Signal and Discord.

| Owner binding | Agent | Signal alias | Discord binding |
| --- | --- | --- | --- |
| `family` | Freyja | `family=<number>` | `family=<Discord ID>` |
| `joe` | Cloyd Gibbler | `joe=<number>` | `joe=<Discord ID>` |
| `beth` | Benedict | `beth=<number>` | `beth=<Discord ID>` |
| `liam` | Agent 44 | `liam=<number>` | `liam=<Discord ID>` |
| `system` | Agent Smith | `system=<number>` | `system=<Discord ID>` |

Jenna is intentionally not a sixth agent: until a personal identity is chosen,
her authorized route resolves to Freyja.

## Boundaries

Both paths are direct-message, allowlist, text-only routes. The gateway binds
the sender to one registered agent, marks the request private, and returns one
terminal text response. It never lets a sender choose another person's agent.
Attachments, embeds/components, group messages, duplicate events, unlisted
senders, trace data, and missing final text are withheld. Agent handoffs use
the immutable request/owner/recipient envelope in `AgentHierarchy`; a result
returns only to its requesting agent and owner.

## Controlled acceptance

Run from the Freyja checkout with the project environment:

```bash
python scripts/verify-freyja-6.2-messaging.py
pytest -q tests/test_agent_hierarchy.py tests/test_household_agents.py tests/test_signal_gateway.py tests/test_discord_multi_agent_gateway.py
```

The first command is fully in-memory: it contains no Discord bot credential,
phone number, Iris address, Director credential, or live network call. It must
report all five agent IDs and `acceptance: passed`.

## Enablement

1. Keep all existing services running. Do not alter Nexus, Msty Go, OpenCode,
   OpenWeb, or OpenCodex configuration, ports, endpoints, or credentials.
2. Add only the five explicit Signal aliases to `SIGNAL_ALLOWED_SENDERS`.
3. Set `DISCORD_ENABLED=true`, populate `DISCORD_ALLOWED_SENDERS` with the five
   owner-to-Discord-ID bindings, and use a dedicated Discord-to-Director token.
4. Install the project dependencies and start `python scripts/run-discord-transport.py`.
   The optional transport authenticates Discord events and converts DMs into
   `DiscordInboundMessage`; its Discord bot token stays outside this gateway
   and Director. Enable the Discord Message Content intent for that bot.
5. Run controlled acceptance before enabling the transport. Confirm the
   Director `/endpoints` response shows the five active agents and the disabled
   or enabled Discord household-gateway entry as appropriate.

## Rollback

Set `DISCORD_ENABLED=false` and stop only the Discord transport. To disable a
single person, remove only their `DISCORD_ALLOWED_SENDERS` binding. Signal,
iMessage, Director, Nexus, Msty Go, OpenCode, OpenWeb, and OpenCodex continue
unchanged. If a connector token may have leaked, rotate that dedicated token;
do not rotate unrelated service tokens as part of this rollback.
