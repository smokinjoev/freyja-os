# Unified Freyja sign-in

Authentik is the Freyja household identity provider. LibreChat and Open WebUI
remain responsible for their own authorization and data; Authentik only proves
who signed in. Home Assistant is intentionally excluded because it does not
provide a supported native OIDC provider.

The family-facing boundary is a single Tailscale HTTPS front door. The static
landing page and applications that do not support native OIDC sit behind
`oauth2-proxy`; applications with native OIDC reuse the Authentik browser
session. Family members authenticate once at the front door instead of keeping
separate passwords for every compatible application.

## Security boundary

- Keep Authentik bound to loopback and publish it through Tailscale Serve.
  Do not expose its container port to the public internet.
- Bind protected application backends to loopback. A gateway is not a security
  boundary while its upstream port is still reachable from LAN or Tailscale.
- Use `https://atlas.tail3995b4.ts.net:9445/` as the family entrance. Do not
  publish the landing page's loopback backend on port 9091.
- Atlas also binds the same HTTP service to `10.1.10.78:9002` for onboarding
  from the trusted home LAN. Do not port-forward this listener, and use the
  Tailscale HTTPS endpoint outside the home network.
- Pin and review `AUTHENTIK_VERSION`; never deploy an implicit `latest` image.
- Keep one tested local administrator in each client application.
- Require verified email addresses in Authentik before using account merge.
- Back up the PostgreSQL volume and `.env` before upgrades.

## Household MFA policy

- Enroll every interactive user in TOTP (Google Authenticator-compatible) or
  WebAuthn/passkeys. Issue static recovery codes at enrollment.
- Require password plus an enrolled authenticator for administrator sign-in.
- Require a fresh authenticator validation in the password-change and
  credential-management flows so a stolen session cannot silently change
  passwords or MFA devices.
- Do not treat Google OAuth social login as a second factor. It is an optional
  external primary identity source and needs separate Google OAuth client
  credentials.

## Start the identity provider

```sh
cd deploy/compose/authentik
cp .env.example .env
# Fill the reviewed version and generated secrets, then:
docker compose config
docker compose up -d
```

On Atlas, publish private HTTPS without disturbing the existing port 443 route:

```sh
sudo tailscale serve --bg --https=9444 http://127.0.0.1:9002
```

Publish the front door and protected Quick Code endpoint:

```sh
sudo tailscale serve --bg --https=9445 http://127.0.0.1:9092
sudo tailscale serve --bg --https=9446 http://127.0.0.1:4098
docker compose --env-file .family-gateway.env \
  -f family-gateway.compose.yaml up -d
```

Both proxies use the same OIDC client, cookie name, and cookie secret. Because
the public endpoints share one HTTPS hostname, the authenticated browser
session is valid across their ports. Keep the portal backend on
`127.0.0.1:19091` and OpenCode on `127.0.0.1:4097`.

Complete initial setup at
`https://atlas.tail3995b4.ts.net:9444/if/flow/initial-setup/`
and create a recovery administrator. Configure two OAuth2/OIDC providers:

Docker containers on Atlas cannot loop back through Tailscale Serve. Generate
an internal CA and certificate for `atlas.tail3995b4.ts.net` under the ignored
`tls/` directory, then start `internal-oidc-proxy`. It joins the Open WebUI and
LibreChat networks with that DNS alias. Mount `tls/ca.crt` as an extra trusted
CA in each client; browsers still reach the same issuer through Tailscale
Serve, while backend discovery and token exchanges stay on Docker networks.
Never commit the CA private key or generated client secrets.

| Application slug | Redirect URI |
| --- | --- |
| `librechat` | `http://<atlas>:3080/oauth/openid/callback` |
| `open-webui` | `http://<atlas>:3001/oauth/oidc/callback` |

Use confidential clients, exact redirect URIs, and `openid profile email`
scopes. Each application gets a different client ID and secret. Restrict both
applications to the Freyja household group.

## Migration sequence

1. Back up the LibreChat MongoDB and Open WebUI data volume. Record the email
   and role of every existing account without recording password hashes.
2. Configure the two clients in Authentik and copy each client ID and secret to
   its service's private `.env` file.
3. Enable SSO while retaining local login:
   - LibreChat: `ALLOW_SOCIAL_LOGIN=true`; leave social registration and auto
     redirect false.
   - Open WebUI: `ENABLE_OAUTH=true`; leave OAuth signup, email merge, and auto
     redirect false.
4. Test the recovery administrator, then test a non-admin account in a private
   browser window. Confirm its chats, agents, API keys, files, and role resolve
   to the existing account.
5. For migration only, enable verified-email linking:
   `OAUTH_MERGE_ACCOUNTS_BY_EMAIL=true` in Open WebUI and social registration in
   LibreChat. Sign each approved account in once and confirm ownership. Turn
   merge off afterwards.
6. After every account is linked, enable new-account creation only if desired.
   Set `OPENID_AUTO_REDIRECT=true` for LibreChat. For Open WebUI set
   `ENABLE_LOGIN_FORM=false` and `OAUTH_AUTO_REDIRECT=true`; its recovery form
   remains available at `/auth?form=true`.

Do not disable or delete local recovery administrators during this rollout.

The Atlas deployment keeps the Open WebUI recovery form enabled but uses
`OAUTH_AUTO_REDIRECT=true` for normal entry. Its host port is bound to
`127.0.0.1:3001`; Tailscale Serve on HTTPS port 443 is the only public route.

## Rollback

Restore `ALLOW_SOCIAL_LOGIN=false` in LibreChat and `ENABLE_OAUTH=false` plus
`ENABLE_LOGIN_FORM=true` in Open WebUI, then recreate only those application
containers. This does not delete linked users or application data. Authentik
can remain running while the cause is investigated.
