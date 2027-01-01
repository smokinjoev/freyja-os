from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path


DB = Path("/app/backend/data/webui.db")
MODEL_ID = "agent/freyja-coder"
BASE_MODEL_ID = "smith-orchestrator"
SYSTEM_PROMPT = (
    "You are Smith, Joe's coding assistant. For coding requests, start with "
    "cloyd_smith.submit; include independent check_commands when the task has "
    "clear pass/fail checks. Use cloyd_smith.status and cloyd_smith.follow_up "
    "to track and steer the job. Inspect the actual worker output and recorded "
    "verification before reporting what worked or remains unfinished. Never "
    "claim a file changed or a check passed unless the run evidence shows it."
)


def main() -> None:
    connection = sqlite3.connect(DB)
    backup = DB.parent / "backups" / f"smith-model-before-evidence-prompt-{time.strftime('%Y%m%d-%H%M%S')}.db"
    backup.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(backup) as destination:
        connection.backup(destination)
    row = connection.execute("select params from model where id = ?", (MODEL_ID,)).fetchone()
    if row is None:
        raise RuntimeError(f"OpenWebUI model {MODEL_ID!r} was not found")
    params = json.loads(row[0] or "{}")
    params["system"] = SYSTEM_PROMPT
    cursor = connection.execute(
        "update model set base_model_id = ?, params = ?, updated_at = ?, is_active = 1 where id = ?",
        (BASE_MODEL_ID, json.dumps(params), int(time.time()), MODEL_ID),
    )
    connection.commit()
    print(json.dumps({"model": MODEL_ID, "base_model_id": BASE_MODEL_ID, "backup": str(backup), "rows_updated": cursor.rowcount, "system": SYSTEM_PROMPT}, indent=2))
    connection.close()


if __name__ == "__main__":
    main()
