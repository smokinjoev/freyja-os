# Freyja 6.1: Discord parent-agent path on Iris

## Safety invariant

The Discord transport may delegate only a private direct-message from the one
configured parent user. It accepts text only and makes one non-streaming call
to Iris's dedicated parent-agent `/delegate` endpoint. Iris may return exactly
one JSON member, `final`, containing text. Any stream event, tool trace, media,
additional JSON member, malformed response, or upstream failure is withheld;
the user receives the generic safe error instead.

The path is disabled by default. Enabling it does not alter Signal, iMessage,
Telegram, Director routing, or existing inference endpoints.

## Controlled acceptance validation

From the Freyja checkout, use the project virtual environment and run:

```bash
python scripts/verify-discord-parent-agent.py
pytest -q tests/test_discord_parent_agent_gateway.py
```

Acceptance requires both commands to pass. The first command uses an in-memory
Iris stand-in, has no Discord or Iris credential, and must report only the
deterministic final `FREYJA_DISCORD_PRIVATE_DELEGATION_OK`. It verifies the
request's `/delegate` route and `final-only` / `text-only` headers. The test
suite additionally confirms that groups, another user, attachments, and a
parent response containing anything other than `final` are not delivered.

## Limited enablement

1. Set the `DISCORD_PARENT_AGENT_*` values in the private host environment.
   Use the private Iris URL and a distinct parent-agent bearer token; do not
   reuse the Director connector token.
2. Keep `DISCORD_DIRECT_MESSAGES_ONLY`, `DISCORD_TEXT_ONLY`, and
   `DISCORD_FINAL_ONLY` set to `true`. Set the parent user ID in both the
   allowlist and `DISCORD_PARENT_USER_ID`.
3. Run the controlled validation again before attaching the Discord transport.
4. Attach a transport that normalizes Discord messages into
   `DiscordInboundMessage`. The gateway intentionally does not hold a Discord
   bot token or implement Discord transport polling.
5. Verify `/endpoints` lists `iris-discord-parent-agent` as enabled and retains
   final-only/text-only modes. Do not use its reachability field as acceptance
   evidence; it intentionally avoids a live probe.

## Rollback

Set `DISCORD_PARENT_AGENT_ENABLED=false` and stop only the Discord transport.
No Director or other connector restart is required. Preserve the private
configuration for investigation, but rotate the dedicated Iris token if its
exposure is suspected. Existing services and endpoints are unaffected.

## Endpoint registry

| ID | Node | Private role | Input | Output | Default |
| --- | --- | --- | --- | --- | --- |
| `iris-discord-parent-agent` | Iris | Discord parent-agent delegation | DM text from configured parent only | exactly one `final` text field | disabled |

The runtime registry exposes the same entry at Director `/endpoints`, with no
credential or user identifier values.
