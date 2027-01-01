import plistlib
from pathlib import Path


def test_phone_launchagent_uses_the_standalone_loopback_service():
    plist = Path(__file__).resolve().parents[1] / "scripts/com.freyja-os.road-mode.plist"
    with plist.open("rb") as stream:
        config = plistlib.load(stream)
    args = config["ProgramArguments"]
    assert args[0] == config["WorkingDirectory"] + "/.venv/bin/uvicorn"
    assert args[1] == "freyja.road_mode_app:app"
    assert args[args.index("--host") + 1] == "127.0.0.1"
    assert args[args.index("--port") + 1] == "8010"
