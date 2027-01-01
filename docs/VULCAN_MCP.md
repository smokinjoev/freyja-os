# Freyja Vulcan MCP

## Endpoint and purpose

- Streamable HTTP MCP: `http://100.94.80.21:8770/mcp`
- Health: `http://100.94.80.21:8770/healthz`
- Network boundary: Tailscale address only; the service is not bound to LAN or public interfaces.
- Authentication: bearer token in `/home/joe/.config/freyja/vulcan-mcp.env` (mode `0600`). Atlas has a private copy at `~/.freyja/vulcan-mcp-token`.

The model receives only three schemas:

- `tools.search` searches the complete current catalog and returns up to three relevant definitions by default.
- `tools.call` invokes a discovered tool and preserves Director authorization and confirmation policy.
- `tools.profile` reports catalog size, sources, and confirmation-gated tools.

The live catalog is assembled from the Director registry plus Vulcan media, a bounded coding-status adapter, and scoped Atlas Home Memory. The validated catalog contains 73 capabilities (69 Director, two media, coding status, and Home Memory); it is not limited to the smoke-test examples. Catalog entries are cached for 30 seconds, but schemas are fetched only after a search. This prevents all underlying schemas from entering every model prompt.

## Service operation

```bash
systemctl --user status freyja-vulcan-mcp.service --no-pager
journalctl --user -u freyja-vulcan-mcp.service -n 100 --no-pager
systemctl --user restart freyja-vulcan-mcp.service
curl -fsS http://100.94.80.21:8770/healthz
```

The installed unit is sourced from `deploy/systemd/freyja-vulcan-mcp.service`. It reads the existing local-media credential rather than copying it into the repository. The service has a 256 MiB memory ceiling; media model memory remains owned by the existing serialized media worker.

Live weather uses the existing Director/Open-Meteo implementation. It is enabled by the reversible drop-in:

`~/.config/systemd/user/freyja-paralegal-director.service.d/20-vulcan-mcp-weather.conf`

Apple-native tools reuse the authenticated Iris MacAgent service through:

`~/.config/systemd/user/freyja-paralegal-director.service.d/30-vulcan-mcp-macagent.conf`

Its shared token is stored separately in `~/.config/freyja/macagent.env` with mode `0600`; the credential is not committed. Director authorization and each tool's existing confirmation policy still apply.
The Director allows up to 35 seconds for MacAgent calls so the first macOS Automation consent dialog can be answered without producing a premature proxy timeout.

## Open WebUI configuration

Atlas Open WebUI 0.14.1 has one MCP connector:

- ID: `freyja-vulcan`
- URL: `http://100.94.80.21:8770/mcp`
- Type: `mcp`
- Auth: bearer
- Enabled with read access for Open WebUI users

Each configured family model has only `server:mcp:freyja-vulcan` in `meta.toolIds`; Cloyd's obsolete `cloyd_media_defaults` filter is removed. Open WebUI tool search keeps `tools*` and `freyja-vulcan_tools*` loaded, so this three-schema gateway is not wrapped in a second deferred catalog.

## Multi-agent client configuration

The Tailscale endpoint is `http://vulcan-1.tail3995b4.ts.net:8770/mcp`
(`http://100.94.80.21:8770/mcp` is the equivalent direct Tailnet address).

Open WebUI uses one visible connector, `freyja-vulcan`, on Freyja, Cloyd,
Benedict, Agent 47, and JennaCide. The connector forwards the authenticated
`{{USER_ID}}` and selected `{{MODEL_ID}}` in custom headers. The gateway accepts
those headers only with the Open WebUI-specific bearer credential and maps the
pair to a server-side agent/person identity. This keeps one visible Freyja model
while separating Joe and Beth at the gateway.

LibreChat defines identity-specific Streamable HTTP servers and pins exactly one
server in each `modelSpecs` entry. Use LibreChat's `apiKey` configuration with
`source: admin` and `authorization_type: bearer`; a plain static `headers` entry
is not applied during startup inspection in the deployed LibreChat version.
Allow `vulcan-1.tail3995b4.ts.net` under `mcpSettings.allowedDomains`.

LibreChat also exposes a `Vulcan Local` custom endpoint through
`modelSpecs.addedEndpoints`. It lists the active physical local chat, coding,
and vision models explicitly for Agent Builder. Model fetching is disabled so
Nexus cloud-proxy, image, embedding, and retired backup entries do not leak into
the generic local-model picker.

Credentials live outside Git in mode-0600 files. On Vulcan they are in
`~/.config/freyja/vulcan-mcp-identities.env` and
`~/.config/freyja/vulcan-mcp-client-tokens.json`. Atlas has the client-token
copy at `~/.freyja/vulcan-mcp-client-tokens.json`; LibreChat's active YAML and
environment file are also mode 0600.

LobeHub uses agent-scoped connectors through a private Atlas identity proxy.
The proxy reads the existing identity-token bundle and injects exactly one
LibreChat-class credential for each named agent; LobeHub stores no MCP bearer
token. Its connector URLs are private Compose-network addresses under
`http://lobehub-mcp-proxy:8789/mcp/<agent>`. The proxy must not publish a host
port. LobeHub tool permissions remain `Ask` for `tools.call`, while
`tools.search` and `tools.profile` may run automatically.

Rollback exports are written before platform changes. The Open WebUI export for
this rollout is under `backups/openwebui-mcp-per-user-20261221T232030Z` on
Atlas. LibreChat has timestamped `librechat.yaml.pre-vulcan-per-user-*` and
`.env.pre-vulcan-per-user-*` copies in `/home/joe/librechat`.

Reapply the model binding with:

```bash
python3 scripts/configure-openwebui-vulcan-mcp.py
```

The script exports the previous Cloyd model JSON to `~/freyja-os/backups/cloyd-vulcan-mcp-<timestamp>.json` before each update.

## Permission behavior

The gateway identifies calls as Cloyd/Joe and forwards them to the existing Director registry. It does not add a shell or bypass tool policy. Any catalog tool whose `confirmation_policy` is not `none` returns `approval_required` until `tools.call` is repeated with `confirmed=true`. Cloyd is instructed to set that flag only after explicit user confirmation.

Generated images and music are returned as MCP image/audio content blocks. Apple Music playback remains a separate confirmation-gated MacAgent action.

Open WebUI also retains its own per-call approval UI. The native validator can reproduce those clicks with `--approve-tools`; omitting that option intentionally leaves a pending approval:

```bash
python3 scripts/validate-openwebui-native-tool-loop.py \
  "What is the current weather in Scranton, Pennsylvania?" --approve-tools
```

## Rollback

1. On Atlas, restore the latest pre-change Cloyd JSON through the Open WebUI model update API, or use the model history in Workspace Models.
2. Remove the `freyja-vulcan` connector from **Admin Settings → Connectors**.
3. On Vulcan: `systemctl --user disable --now freyja-vulcan-mcp.service`.
4. Remove the weather and MacAgent drop-ins only if those integrations should return to disabled, then daemon-reload and restart the Director.

No existing Director, media, MacAgent, memory, or coding implementation is deleted by this deployment.
