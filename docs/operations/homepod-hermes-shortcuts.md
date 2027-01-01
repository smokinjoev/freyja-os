# HomePod access to Hermes Freyja

Prepared on Iris on 2026-11-29. Iris supplies Apple Shortcuts creation/signing and
iCloud synchronization; the actual Freyja remains the Hermes profile on Atlas.
There is no new voice server or separate agent runtime.

## Prepared shortcuts

- **Ask Freyja** prompts for a question and speaks Freyja's answer.
- **Freyja Morning Briefing** requests a brief read-only calendar/home briefing.
- **Freyja Home Status** requests a brief read-only Home Assistant update.

Signed, ready-to-import files are on Iris under
`~/Desktop/Freyja HomePod Shortcuts`. The original Ask Freyja action graph was
backed up privately before preparing the replacement. Its old URL pointed to
`10.1.10.136:8300`; the current Iris LAN address differs, and that legacy route is
not the Hermes voice path.

The files must be imported through Apple Shortcuts. Replace the old **Ask Freyja**
when prompted, then allow iCloud to sync to the user's iPhone/iPad. Enable
**Recognize My Voice** and **Personal Requests** for the intended HomePods in the
Home app if not already enabled. Say “Hey Siri, Ask Freyja,” then answer its prompt.
The other phrases are their shortcut names.

The executing Apple device needs access to the private Tailscale network. Do not
assume a HomePod itself has Tailscale installed. Personal Requests uses the user's
Apple device and account. An actual spoken HomePod test remains necessary after
import and sync; signing files and testing HTTP do not establish that step.

## Native API flow

The shortcuts call the existing authenticated Hermes Responses endpoint:

```text
POST http://100.119.235.114:8650/v1/responses
```

The body uses string fields `model=freyja`, `input`, voice-specific `instructions`,
and a dedicated `conversation=homepod-joe`. Native Hermes stores the conversation
and uses its existing tools, compaction and memory. Voice instructions request
brief natural speech without Markdown while preserving household action policy.
No calendar/device writes or email sends are performed to test connectivity.

The action graph takes the last item of `output` (the final message), then the first
item of its `content`, then `text`, and passes that text to Speak Text. This avoids
speaking the reasoning item that can precede the final message.

Connection credentials, unsigned sources, original backup, and build manifest live
under `~/.config/freyja-os/homepod` with private permissions. Signed files also
contain the caller credential: keep them private and never put them in the public
dashboard directory or source control. The source generator
`ops/hermes/family/build_homepod_shortcuts.py` reads the private connection file.

## Verification and remaining installation

- Existing Iris shortcut library inspected read-only.
- Native Hermes Responses request returned `completed`, with a spoken answer from
  Freyja and output containing reasoning followed by the final message.
- All three files successfully signed by Apple's `shortcuts sign`.
- Import/Apple runtime execution and physical HomePod speech remain unverified
  until Iris is unlocked and the user completes the HomePod test.
- The local model took about 32 seconds for the initial no-tool check. Tool requests
  can take longer; measure Siri behavior before claiming routine voice reliability.

Apple references: [Run shortcuts with Siri](https://support.apple.com/guide/shortcuts/run-shortcuts-with-siri-apd07c25bb38/ios),
[Personal Requests and voice recognition](https://support.apple.com/en-my/108397),
[Command-line signing](https://support.apple.com/en-gb/guide/shortcuts-mac/apd455c82f02/mac).
