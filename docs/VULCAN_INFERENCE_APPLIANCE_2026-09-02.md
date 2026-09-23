# Vulcan — Freyja 5.0 inference-plane operator report

Final audit: **2026-09-02, 13:53 EDT**. **Operational stabilization complete.** The operator explicitly deferred further reboot testing while arranging a network KVM. Reboot/KVM and physical no-desktop acceptance are deferred checks, not claims of verified operation. No partition changes were made during this stabilization work.

## 1. System status

- Ubuntu 26.04.1 LTS; kernel 7.0.0-30-generic; BOSGAME BeyondMax; AMD Ryzen AI MAX+ 395 / Radeon 8060S-class GPU.
- Linux reports approximately 30.5 GiB host RAM and 8 GiB swap; 24 GiB available before final inference, swap unused. GPU sysfs previously reported a 96 GiB VRAM aperture. Physical installed RAM/firmware UMA allocation is not independently verified; do not add these as independent physical-memory figures.
- KIOXIA NVMe: 1.8 TiB. Root: 595 GiB usable, 173 GiB available. `/data`: approximately 1.3 TiB usable and available.
- No failed system or user units at final audit. Nexus, SSH, Tailscale, and system Ollama are running. No container runtime was observed in the initial inventory.
- Current boot ID: `1b56cc94-068a-4b29-b4b1-6fc128388217`, booted at 13:41:55 EDT.

## 2. Addresses

| Connection | Address |
|---|---|
| Ethernet LAN | `10.1.10.114/24`, interface eno1; DHCP, gateway 10.1.10.1 |
| Tailscale | `100.94.80.21`, node vulcan-1 |
| Tailscale IPv6 | `fd7a:115c:a1e0::b83b:5016` |
| Iris, previously verified remote client | `100.115.228.56`, user freyja |

## 3. Nexus endpoints and authenticated access

- Preferred client OpenAI base: `http://100.94.80.21:3939/v1` through Tailscale.
- LAN OpenAI base: `http://10.1.10.114:3939/v1`.
- Local OpenAI base: `http://127.0.0.1:3939/v1`.
- Public process checks: `/health`, `/version`; these do not test authentication.
- Runtime 0.5.0 listens on IPv4/IPv6 wildcard port 3939. Missing and invalid tokens each receive HTTP 401 for **both catalog and generation**. Valid-token inference passes.
- LAN HTTP has no application-layer TLS; use Tailscale for restricted traffic. Firewall/ACL restrictions are not independently audited.
- Existing `https://vulcan-1.tail3995b4.ts.net` still forwards to legacy Ollama **11434**, not Nexus. That path bypasses Nexus policy; preserve until existing consumers migrate.

## 4. Service and desktop startup

**Runtime:** joe's enabled `msty-nexus-runtime.service`, attached to default.target, with user lingering enabled. Restart=always, RestartSec=5, stop timeout 30 seconds, UMask=0077, no restart rate limit. Current PID 12090, active, zero restarts since repair.

- Unit: `/home/joe/.config/systemd/user/msty-nexus-runtime.service`
- Executable: `/home/joe/.config/Msty Nexus Runtime/app-runtime/versions/0.5.0/msty-nexus`
- Working directory/database: `/home/joe/.config/Msty Nexus Runtime/nexus.db`
- Environment: `/home/joe/.config/freyja/msty-nexus-runtime.env`, mode 0600
- Operator credential: `/home/joe/.config/freyja/msty-nexus-token`, mode 0600

**Nexus desktop:** `/home/joe/.local/bin/freyja-nexus-desktop` starts/waits for the service and connects to localhost:3939 with the existing credential. It sets `MSTY_NEXUS_APP_BOOTSTRAP=false`, so the desktop does not start a competing runtime. The installed binary's environment handling was inspected to establish this setting. Process and lifecycle tests confirm one runtime independent of the GUI.

Autostart is enabled in `/home/joe/.config/autostart/org.wails.mstynexus.desktop`; both per-user menu launchers invoke the wrapper. Desktop-file validation passes. Open Nexus normally to edit models, presets, and providers; close it afterward without stopping inference. Use systemd to manage the runtime. Keep wrapper settings intact if changing Nexus's own startup registration.

**ChatGPT/Codex:** automatic graphical login for joe is enabled, and `/home/joe/.config/autostart/chatgpt.desktop` launches `/usr/bin/chatgpt`. Its launch was observed at 13:42:03 after reboot; the operator confirmed no password prompt. At the operator's explicit request, the Login keyring password was removed for unattended startup. Its saved secrets are no longer encrypted by a keyring password; file permissions remain 0600. No saved credentials were printed.

## 5. Models and local routing

Authenticated catalog: **12 local models plus 6 presets**. One configured provider: `external-ollama`, enabled, `http://127.0.0.1:11434/v1`. No configured cloud provider. Every preset has preferLocal=true, allowFallbacks=false, allowPaidFallback=false.

| Preset | Local model |
|---|---|
| `@preset/freyja-fast-local` | `qwen2.5:7b` |
| `@preset/freyja-strong-local` | `qwen2.5:32b-instruct` |
| `@preset/freyja-private-local` | `qwen2.5:32b-instruct` |
| `@preset/benedict-paralegal-local` | `qwen2.5:32b-instruct` |
| `@preset/freyja-coder` | `qwen3-coder-next:q4_K_M` |
| `@preset/freyja-vision-docs` | `qwen2.5vl:72b` |

Other catalog models: `gpt-oss:120b`, `gpt-oss:20b`, `qwen2.5:72b`, `qwen3:30b-a3b`, `qwen3.5:122b-a10b`, `minicpm-v:latest`, `nomic-embed-text:latest`, and `hf.co/bartowski/Qwen_Qwen2.5-VL-32B-Instruct-GGUF:Q6_K`. Direct model IDs use the `external-ollama/` prefix.

Benedict's local-only route is verified with synthetic input. Preset locality does not enforce per-agent document authorization. The newer data_protection settings are empty, so no additional content-classification policy is claimed. Restricted documents and tool permissions must remain local and scoped on Iris.

## 6. Actual inference results

Final tests traversed **client → Nexus preset → system Ollama → local model → response**, on current Runtime 0.5.0:

| Client target / preset | Result | Time |
|---|---|---:|
| LAN / freyja-fast-local | HTTP 200, qwen2.5:7b, exact VULCAN_READY | 0.122 s |
| Tailscale address / benedict-paralegal-local | HTTP 200, qwen2.5:32b-instruct, exact VULCAN_READY | 5.333 s |

Each request used 36 input / 5 output tokens. Database usage records at 17:53:00 and 17:53:05 UTC confirm the resolved external-ollama model, success, and no route fallback. Missing/invalid tokens were rejected on catalog and generation during both tests. SQLite quick_check returned `ok`.

Earlier independent Iris acceptance passed at 13:01 EDT on the prior 0.4.1 runtime: qwen2.5:7b returned VULCAN_READY in 2.171 seconds; operator output and the matching Nexus database record corroborated it. Final 0.5.0 LAN/Tailscale tests ran from Vulcan itself and do not establish independent ingress after the upgrade. That combined remote acceptance is deferred with operator/KVM testing.

Repeatable verifier:

```sh
python3 /home/joe/freyja-os/scripts/verify-vulcan-nexus.py --base-url http://100.94.80.21:3939
```

It reads a private token file, rejects missing/invalid authentication, requires the requested catalog model, and checks actual generation. `--model`, `--token-file`, and `--timeout` are supported. It never prints credentials or arbitrary response/error bodies. On Iris use its own securely provisioned token file; do not paste tokens into chat.

## 7. Runtime and resource state

Only one Nexus runtime is active. Its previously unused managed Ollama at 39434 is disabled/stopped; that port is absent. System Ollama remains the executor for Freyja 4.1 and Nexus.

Final smoke-test models were unloaded explicitly; `/api/ps` is empty. No indefinite large-model boot warming is enabled. During testing qwen2.5:7b reported all 6.5 GB of model allocation in VRAM. These are functional smoke tests, not throughput/concurrency benchmarks.

Legacy LM Studio/llmster at Tailscale port 1234 and compatibility proxies 8088/8090 remain intact. LM Studio advertises its existing embedding model and uses approximately 334 MiB RSS. Its listener is on the Tailscale address, not localhost. No persistent Msty Go agent service was installed here.

## 8. Remote administration

SSH and tailscaled are active/enabled. Independent Iris ingress was established before the upgrade, as described above. This agent lacks an authenticated outbound Iris SSH session and noninteractive sudo still requires administrator authentication.

The operator wants to control Vulcan from Iris and is arranging a network KVM for desktop, firmware, and recovery access. Splashtop Streamer already exists; GNOME Remote Desktop is installed but disabled. Chrome Remote Desktop was not installed and no additional remote-access account was linked. Remote graphical access is not required for current inference service operation.

## 9. Problems repaired and remaining boundaries

Repaired: stale unit/database paths, stale operator credential, desktop-owned Nexus lifecycle, unused duplicate Ollama, failed indefinite warmer, missing ChatGPT autostart, keyring prompt under automatic login, and missing Nexus desktop autostart.

The manually opened Nexus desktop launched 0.5.0 and migrated the database, making the previous 0.4.1 unit incompatible. The resulting restart loop was stopped. Current data/configuration were backed up, the service was moved to installed 0.5.0, and GUI runtime bootstrap was disabled through the wrapper. **Do not point the unit back at 0.4.1 against the migrated database.**

Remaining boundaries: direct legacy Ollama access bypasses Nexus; dedicated client identities and Iris document/tool permissions still belong to deployment work. Coder/vision/multimodal/concurrency workloads, firewall/ACL review, hardware memory allocation, and firmware power-restoration behavior are not covered by the completed smoke tests.

## 10. Changes, backups, and rollback

Backups outside Git:

- `/home/joe/.config/freyja/recovery/inference-appliance-20260902-120558`: original unit/autostart/env/token/database and Serve state.
- `/home/joe/.config/freyja/recovery/nexus-desktop-autostart-20260902-134816`: configuration and online SQLite backup after GUI migration, plus the earlier detailed operator-report history. Directory 0700, database/history 0600.

Current changes are user-scoped service, launcher, environment/credential reconciliation, lingering, GUI startup, and disabled unused runtime/warmer. The repository has two new uncommitted artifacts: this report and `scripts/verify-vulcan-nexus.py`. Existing tracked repository files were not changed.

To undo desktop autostart, disable its user autostart entry while retaining the runtime service. For full service rollback, first stop the GUI and service and back up current data; restore a **matching runtime version and database backup together**, plus its compatible configuration. Restoring an older database discards subsequent edits. Never restore the old service unit alone. No partition rollback is involved in these service changes.

## 11. Reboot persistence and deferred acceptance

Earlier reboots demonstrated service recovery with automatic graphical login. ChatGPT prompt-free startup is verified. Closing/reopening the new Nexus desktop left the current 0.5.0 runtime PID unchanged, healthy, with zero restarts; subsequent authenticated inference passed.

The revised 0.5.0 service/Nexus desktop autostart has not been reboot-tested. Actual operation with display-manager stopped has not been exercised. **The operator explicitly requested deferring further reboot testing while obtaining a KVM and proceeding with the goal.** These checks are recorded as deferred, not failed and not silently counted as passed.

## 12. Windows migration readiness

**Unattended sole-OS readiness: NOT YET VERIFIED; hardware/boot acceptance deferred by the operator.** Current Linux inference operation is verified. The main Windows partition was already formatted as ext4 `/data` in a separate user-authorized task. No partition operation was performed during this stabilization work.

| Partition | Size | Current role |
|---|---:|---|
| nvme0n1p1 | 100 MiB | FAT32 shared EFI; mounted /boot/efi — preserve |
| nvme0n1p2 | 16 MiB | Microsoft reserved — preserved |
| nvme0n1p3 | approximately 1.2 TiB | ext4 Data, mounted /data |
| nvme0n1p4 | 1000 MiB | NTFS recovery — preserved |
| nvme0n1p5 | 604.9 GiB | Linux root — preserve |

Ubuntu is BootCurrent 0000 and first in BootOrder. Firmware recreated active Windows Boot Manager despite the operator disabling its old entry; current order includes Ubuntu, Windows, CD/DVD, removable media, and network. This explains why setting Ubuntu-only once did not permanently remove the recovery path. Do not claim firmware recovery is disabled. Keep the shared EFI partition; no further partition cleanup is needed for inference.

The valid `/data` fstab entry was preserved. Verify backup status before any future storage migration. Moving model storage to `/data` can be a separate copy-and-verify change; current models remain at their established location. Do not run the discovered historical Windows wipe script.

## 13. Next Freyja 5.0 deployment actions

1. Configure Iris clients with `http://100.94.80.21:3939/v1`, dedicated Nexus client tokens, and semantic preset names. Keep the bootstrap credential private to Vulcan.
2. Run persistent Msty Go logical agents on Iris. Keep Apple capabilities, document retrieval, and restricted Benedict data/tool access there. Use MCP boundaries where appropriate.
3. Keep Freyja Gateway focused on deterministic identity, authorization, policy, and channel handling. Route model selection through Nexus presets.
4. Migrate Freyja 4.1 consumers incrementally; validate before retiring direct Ollama, proxy, or LM Studio paths. Add workload-specific coder/vision and concurrency acceptance when those consumers are deployed.
5. When the KVM is available, perform the deferred boot/no-desktop/remote-ingress and firmware power-restoration checks. Revisit the firmware's Windows recovery entry then; no partition change is necessary for this follow-up.

Product references: [Nexus overview](https://docs.msty.ai/nexus/overview), [settings](https://docs.msty.ai/nexus/settings), [gateway](https://docs.msty.ai/nexus/gateway), and [security](https://docs.msty.ai/nexus/security). Machine findings and timings above are direct observations; deferred tests are explicitly identified.
