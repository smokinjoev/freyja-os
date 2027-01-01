# Open WebUI push trial

Installed on Atlas on 2027-01-01 for Open WebUI 0.14.3 at
https://atlas.tail3995b4.ts.net/. Access remains Tailnet-only.

The root Tailscale Serve route now forwards to the loopback Node adapter on
3002, which forwards ordinary HTTP and WebSocket traffic to Open WebUI on 3001.
The adapter serves `/oc-sw.js`, appends the page script to `/static/loader.js`,
and runs the upstream `/oc-push-state` cookie/account/origin checks locally.
It uses the upstream Worker implementation unchanged except for loading its two
script imports from disk and directing its fetches to the local Open WebUI.

Upstream: https://github.com/Eliav2/open-webui-pwa-push
Pinned revision: `df4758cec4a5fe4e554e5011ed5948212067b169` (MIT).
The deployed checkout is in `upstream/`; no automatic updates are enabled.

## Trial settings

- Function `openclaw_web_push` is an active event function.
- Offline cache and chat cache: off.
- Reply and channel previews: off (chat/channel titles may still appear).
- Notification action: mute only. Swipe-to-mark-read: off.
- VAPID private key: `/app/backend/data/web-push/vapid_private.pem` inside
  the existing persistent Open WebUI data volume, mode 0600.
- VAPID subject: `https://atlas.tail3995b4.ts.net`.
- `public-config.json` contains only public configuration and the public key.
- User service `freyja-openwebui-push.service` is enabled; Atlas has linger enabled.
- `pywebpush==2.0.3` installed in the running container; the function also declares
  this dependency in its frontmatter for installation after container replacement.

## Device test (still required)

1. Open the HTTPS address while connected to Tailscale.
2. On iPhone/iPad, add it to the Home Screen and launch from that icon.
3. Tap Enable notifications (or the bell) and allow the browser prompt.
4. Send a request, then background the app before the reply completes.
5. Check that a notification appears and tapping it opens the correct chat.

A cached old loader may delay the Enable notifications UI. Reload first; if
necessary clear cached files for this site without clearing cookies/site data.
Browser permission and actual Apple/Google/Mozilla delivery have not been verified.
The local API key cannot test the human-session endpoint; it correctly returns
403 there. Account-bound state enrollment must be tested with a browser session.

Proactive responses are covered only if the producing integration publishes the
completion event after saving the reply. Channel coverage has upstream event and
connected-client limitations; this trial has not changed User Webhooks settings.

## Validation

`python3 verify.py` on Atlas checks served scripts, no-cache headers, API proxying,
the active event function, and rejection of unauthenticated/invalid-cookie and
foreign-origin state requests. A Socket.IO WebSocket handshake also passed.
HTTPS service-worker delivery was verified after the Tailscale route change.

Upstream Python suite: 100 tests passed in the actual Open WebUI interpreter.
The local encrypted push interoperability test delivered to two synthetic devices.
JavaScript suite: 447 passed, one cancelled because Node exited while a promise
was pending. Re-running its service-worker suite with an 8-second event-loop
keepalive passed all 43 tests, including that test; upstream code was not changed.

## Reproduce installation

Run on Atlas with the existing administrative API key file at
`~/.freyja/open-webui-api-key`. Keep that file and the private key out of Git.

1. Copy this directory to `~/freyja-os/deploy/openwebui-push`.
2. Clone upstream into `upstream` and check out `UPSTREAM_REVISION`.
3. Create `/app/backend/data/web-push` in the Open WebUI container. If absent,
   generate `vapid_private.pem` there with `openssl ecparam -name prime256v1
   -genkey -noout`, under umask 077. Do not rotate an existing key.
4. Install `pywebpush==2.0.3` in the container if missing.
5. Run `python3 install-function.py`. It saves a restricted backup and refuses
   to overwrite an existing function.
6. Copy the service file into `~/.config/systemd/user/`, run
   `systemctl --user daemon-reload`, then
   `systemctl --user enable --now freyja-openwebui-push`.
7. Run `python3 verify.py`, then switch the root route with
   `tailscale serve --bg --https=443 --yes http://127.0.0.1:3002`.

## Rollback

On Atlas:

```sh
tailscale serve --bg --https=443 --yes http://127.0.0.1:3001
systemctl --user disable --now freyja-openwebui-push
```

Disable `Web Push` in Open WebUI Admin Panel → Functions to stop delivery.
The browser service worker may remain registered, but offline caching is off.
Remove site notification permission/unregister the worker on devices if desired.
Do not delete the private key or other functions.

Pre-change function export and full Tailscale Serve configuration:
`/home/joe/freyja-os/backups/openwebui-push-20270101T160830Z/` on Atlas.
Other HTTPS routes were preserved.
