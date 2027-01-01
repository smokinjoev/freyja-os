# Road Mode phone API on Iris

The phone API uses the standalone ASGI application `freyja.road_mode_app:app`.
The existing browser reader is available at `/road` on the Director. The phone
API stores its playback checkpoints separately, keyed by the client's item ID.

For a local run from the development checkout, activate its virtual environment.
Create a private credential file and set `ROAD_MODE_TOKEN_PATH` to its path.
Set `ROAD_MODE_ENABLED=true` and start the application on loopback:

```sh
python -m uvicorn freyja.road_mode_app:app --host 127.0.0.1 --port 8010
```

Run `python scripts/road-mode-pair` in the same environment to generate a
single-use pairing code. Exchange it at `POST /road-mode/pair` and use the
returned bearer token for status, local chat, playback, and batch queue requests.
Pairing codes expire after ten minutes. Devices retain access for 90 days.

The optional Iris LaunchAgent template expects the checkout at
`/Users/freyja/freyja-dev` and a writable `logs` directory there.
Batch jobs are stored locally. A separate worker is required to process them.
