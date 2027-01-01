# Family Dashboard Deployment

`index.html` is the source-controlled Verant Family Landing Page served through
the authenticated Tailscale HTTPS front door at:

```text
https://atlas.tail3995b4.ts.net:9445/
```

The separate Python gateway serves `gateway-index.html`.

Atlas's `cloyd-dashboard-web` container bind-mounts the page from:

```text
/home/joe/cloyd-services/dashboard/index.html
```

The container publishes only to `127.0.0.1:19091`. The front-door
`oauth2-proxy` listens on `127.0.0.1:9092`, and Tailscale Serve terminates HTTPS
on port 9445. Do not restore public port 9091; it bypasses authentication.

## Safe update procedure

1. Edit and review this repository copy first.
2. From a machine with approved Atlas SSH access, preserve the deployed file:

   ```sh
   cp /home/joe/cloyd-services/dashboard/index.html \
      /home/joe/cloyd-services/dashboard/index.html.bak-before-portal-update
   ```

3. Copy the reviewed `index.html` to that bind-mount path.
4. Verify an unauthenticated request to HTTPS port 9445 enters Authentik, an
   approved family member reaches the page after password/MFA, and the old
   LAN/Tailscale port 9091 is unreachable.
5. Commit the repository source and record material endpoint changes in
   `OPS_MANUAL.txt`.

The portal should contain only verified browser-accessible services. Do not add
password-copy buttons, control actions, stale Telegram links, file-share paths,
or unverified endpoints.

The optional Pixal3D link reads `pixal3dUrl` from an access-controlled, deployment-local `portal-settings.json` next to the page. The viewer credential belongs in that file only. The calculator download is sourced from `atlas-dashboard/calculator.py`.
