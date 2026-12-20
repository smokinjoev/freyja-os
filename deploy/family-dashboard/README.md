# Family Portal

A responsive household landing page with Start, Talk to Freyja, Home, Files & documents, and Help. A footer link opens Freyja under the hood, a secondary page for technical links available to signed-in family members. Service links retain their own authorization and login requirements.

## Private sign-in on Atlas

The optional gateway uses Tailscale Serve's authenticated user header and a local allowlist. It listens only on 127.0.0.1. Each family member needs their own approved Tailscale identity and an authorized device. Tagged devices do not receive user identity headers. The portal has no password database and does not log identities. Local processes on Atlas can impersonate headers, so Atlas must be trusted.

This does not sign people into LibreChat, Home Assistant, Nextcloud, or Paperless. Configure each service's supported login and roles separately. Use individual accounts and device password managers. For shared SSO, evaluate a supported OIDC provider for each service before changing its authentication. Never disable service authentication to obtain single sign-on.

## Stage and test

Copy this directory to `~/freyja-family-portal` on Atlas using an approved SSH session. Keep the existing :9091 portal until the new portal is verified. Create `~/freyja-family-portal/members.json` privately on Atlas, outside Git, using this structure with the actual Tailscale login names.

```json
{
  "admin@example.com": {"name": "Family Admin", "role": "admin"},
  "member@example.com": {"name": "Family Member", "role": "family"}
}
```

```sh
chmod 600 ~/freyja-family-portal/members.json
cd ~/freyja-family-portal
python3 -m unittest -v
python3 gateway.py --members members.json --port 9092
```

In another approved Atlas session, inspect existing Serve configuration with `tailscale serve status`. If HTTPS port 9443 is unused, expose the loopback gateway privately.

```sh
tailscale serve --bg --https=9443 http://127.0.0.1:9092
tailscale serve status
```

Use the HTTPS address printed by Serve. HTTPS must be enabled for the tailnet. Do not enable Funnel. Tailnet policy must permit each intended user to reach Atlas on 9443. Use Tailscale device sharing or appropriate tailnet membership and access rules as needed. Verify both approved roles can open the footer link, the technical links are absent from the home screen, and an unlisted account receives 403. Test each service from a family device and verify its own permissions.

## Keep the gateway running

After the foreground test, stop it with Ctrl-C. Install the included user service and start it.

```sh
mkdir -p ~/.config/systemd/user
cp ~/freyja-family-portal/freyja-family-portal.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now freyja-family-portal.service
systemctl --user status freyja-family-portal.service
```

The user service runs under the Atlas account. If it must run without a login, check the host's user lingering configuration with the administrator. Changes to the private allowlist take effect after restarting the service.

## Rollback

Remove only the new Serve listener and stop the new service after checking its port is still the one dedicated to this portal.

```sh
tailscale serve --https=9443 off
systemctl --user disable --now freyja-family-portal.service
```

The original :9091 dashboard remains untouched. Direct links to the underlying services remain governed by their own network and application permissions. The under-the-hood page is a navigation aid and does not secure those services. Review their access rules before inviting family members. The existing service links use HTTP over the tailnet; prefer separately configured HTTPS endpoints before entering credentials on those services.
