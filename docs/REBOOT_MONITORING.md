# Atlas and Vulcan reboot monitoring

The checker is read-only by default and uses fixed SSH commands:

```bash
python3 scripts/check-host-reboots.py
```

For a weekly check, install the user timer on the always-on control host:

```bash
mkdir -p ~/.config/systemd/user
cp deploy/systemd/freyja-reboot-monitor.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now freyja-reboot-monitor.timer
systemctl --user start freyja-reboot-monitor.service
journalctl --user -u freyja-reboot-monitor.service -n 50 --no-pager
```

The timer only reports status; it never reboots a host. Its JSON output is
suitable for a future fixed Agent Smith maintenance tool without granting
Smith a general shell or autonomous reboot authority.

## Remote reboot

The simplest interactive command is:

```bash
ssh -t atlas 'sudo systemctl reboot'
ssh -t joe@vulcan-1.tail3995b4.ts.net 'sudo systemctl reboot'
```

Or use the checker for hosts where SSH keys and a deliberately narrow
passwordless sudo rule are already configured:

```bash
python3 scripts/check-host-reboots.py --reboot --yes
```

Unattended mode uses `sudo -n` and fails closed if a password is needed. Do not
grant broad passwordless sudo. If autonomous reboot is desired, allow only the
exact `/usr/bin/systemctl reboot` command for the dedicated maintenance user,
and first verify that services recover correctly after a manual reboot.

The Vulcan host key must be verified interactively once before scheduled SSH
checks can use it. A host-key error is reported as unreachable rather than
silently accepting a changed key.
