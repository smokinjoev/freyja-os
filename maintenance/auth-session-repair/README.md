# Login return URL and session repair — 2027-01-01

Authentik logs showed successful password/MFA login, application authorization,
and token exchange for Open WebUI. All four Authentik user-login stages already
had `session_duration=days=30` and `remember_me_offset=seconds=0`.

The persisted Open WebUI admin configuration had
`WEBUI_URL=HTTPS://100.119.235.114:3001`, overriding the correct deployment env
value `https://atlas.tail3995b4.ts.net`. Open WebUI uses this persisted URL for
its post-OAuth redirect and fallback origin checks. The old port is a loopback
HTTP service, not the private HTTPS front door. This explains the bad handoff
following successful Authentik authentication.

Applied through the supported admin API on Atlas:

- `WEBUI_URL=https://atlas.tail3995b4.ts.net`
- `BROWSER_SESSION_MAX_AGE=30d` (was `4w`)

The repair reads back both settings and asserts every other admin setting is
unchanged. MFA policy fields are omitted from the write, preserving their
current values. Authentik and its MFA configuration were not changed. No
services were restarted and no existing sessions were revoked.

Backup (restricted file, on Atlas):
`/home/joe/freyja-os/backups/openwebui-auth-session-20270101T161600Z.json`

`repair.py` is intended to run on Atlas with the existing admin API credential;
it prints only the changed public settings and backup filename.

Verification: admin config readback and existing push adapter/API checks pass.
The observed HTTP 428 on session refresh is the application's normal browser
binding challenge, not by itself evidence of failed authentication.

Remaining validation: user must reopen https://atlas.tail3995b4.ts.net/ and
complete normal login on the iPad. New browser sessions should get the 30-day
maximum; a full 30-day retention test has not been performed. Separate browser
profiles/Home Screen app storage, cleared cookies, explicit logout, and session
revocation can still require another login.
