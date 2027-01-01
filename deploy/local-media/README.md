# Local media agents

Open WebUI on Atlas hosts **Image Studio** and **Audio Studio**. Their shared
`local_media` tool calls an authenticated service on Vulcan at port 8890.
Generated files are stored through Open WebUI's file API with the requesting
user as owner. The agents inherit the existing Freyja profile's access grants.

| Operation | Local model | Output |
| --- | --- | --- |
| Images | stabilityai/sd-turbo, FP16 | 512×512 PNG |
| Narration | Piper en_US-lessac-medium or en_US-amy-medium | English WAV |
| Music | facebook/musicgen-small | 3–15 second instrumental WAV |
| Sound effects | cvssp/audioldm-s-full-v2 | 3–15 second WAV |

These are generation tools; image/audio editing, voice cloning and reliable
sung lyrics are not implemented. Model revisions are pinned in `worker.py`
and `download_models.py`. MusicGen and AudioLDM model weights have
noncommercial license terms; consult their upstream model cards before
commercial use.

The service accepts one generation at a time and starts a fresh worker for
each request, releasing the model's memory when it finishes. GPU generation
requires ROCm-capable PyTorch. Speech uses CPU. The systemd unit caps host
memory at 12 GB and CPU at four cores. Runtime model loading is offline-only;
there is no cloud fallback.

## Deployment

Vulcan uses a Python 3.12 environment at
`~/.local/share/freyja-media/.venv`, application files under its `app`
subdirectory, and voices under `voices`. Install PyTorch, torchvision and
torchaudio from the official `https://download.pytorch.org/whl/rocm7.2`
index, then install `requirements.txt`. Run `download_models.py` once with
network access to populate the local Hugging Face cache and Piper voices.

Put a randomly generated shared token in `MEDIA_API_KEY` in the private file
`~/.config/freyja-media/service.env`, alongside
`MEDIA_VOICE_DIR=/home/joe/.local/share/freyja-media/voices`. The same token
belongs in `/app/backend/data/secrets/local-media-key` inside Atlas's Open
WebUI container, with mode 0600. Never commit either credential file.

Install `../systemd/user/freyja-local-media.service` as a user unit, then use:

```sh
systemctl --user daemon-reload
systemctl --user enable --now freyja-local-media
systemctl --user status freyja-local-media
```

Copy `ops/openwebui/local_media_tools.py` and
`ops/openwebui/install_local_media_agents.py` together into the Open WebUI
container. Run the latter with the container's Python. It backs up SQLite and
creates the tool and profiles through Open WebUI's model layer, including
version history. It refuses to overwrite existing profiles or the tool.
Refresh the browser's model list after installation.

Keep streaming enabled for these profiles. Open WebUI 0.12 executes native
tools in its streaming chat flow; a plain non-streaming completion returns
the proposed tool call to the API client without running it.

## Verification and removal

`tests/test_local_media_server.py` checks authentication, request limits,
concurrent-job rejection and timeout cleanup. Live verification must also
exercise all four generation types and authenticated Open WebUI file access.

Remove the two workspace profiles and the `local_media` tool through Open
WebUI, then disable the service with
`systemctl --user disable --now freyja-local-media`. Existing generated files
remain owned by their users and should be managed through Open WebUI.
