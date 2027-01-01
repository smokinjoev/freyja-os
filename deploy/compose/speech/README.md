# Atlas family speech

This deployment provides local Whisper transcription and four Piper voices:
Jenny (`10200`), Alan (`10201`), Lessac (`10202`), and Alba (`10203`). The
OpenAI-compatible bridge listens only on Docker's host gateway at
`172.17.0.1:8181` and exposes `/v1/audio/transcriptions`, `/v1/audio/speech`,
and `/v1/audio/voices`.

Create `bridge/.env` with `SPEECH_API_KEY`, then start the two projects:

```sh
docker compose -f deploy/compose/speech/compose.yaml up -d
docker compose -f deploy/compose/speech/bridge/compose.yaml up -d --build
```

Open WebUI uses `http://host.docker.internal:8181/v1` as its OpenAI-compatible
speech base URL. Per-model voice metadata must use Open WebUI's supported
nested schema, for example `{"voice":{"voice":"jenny"}}`.
