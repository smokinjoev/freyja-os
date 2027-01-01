"""Read-only view of Hermes Smith checkpoints and Iris Pi worker records."""
import asyncio
import json
import shlex
import subprocess
import time
from pathlib import Path

_cache = (0.0, None)
_lock = asyncio.Lock()


def _checkpoints():
    code = """import json,pathlib
p=pathlib.Path('/home/joe/hermes-family/state/profiles/smith/tasks')
print(json.dumps([{'name':f.name,'updated_at':f.stat().st_mtime} for f in p.glob('*.md') if f.is_file()]))
"""
    result = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=3",
         "joe@100.119.235.114", "python3 -c " + shlex.quote(code)],
        capture_output=True, text=True, timeout=5, check=True,
    )
    return json.loads(result.stdout)


def _workers():
    rows = []
    root = Path.home() / ".local/state/freyja/pi-workers"
    for path in root.glob("pi-*/state.json"):
        try:
            data = json.loads(path.read_text())
            rows.append({key: data.get(key) for key in
                         ("job_id", "state", "iteration", "started_at", "finished_at")})
        except (OSError, ValueError):
            continue
    return sorted(rows, key=lambda r: r.get("started_at") or 0, reverse=True)[:50]


async def status():
    global _cache
    async with _lock:
        if time.monotonic() - _cache[0] < 20 and _cache[1] is not None:
            return _cache[1]
        try:
            checkpoints = await asyncio.to_thread(_checkpoints)
            remote = {"reachable": True, "checkpoints": sorted(checkpoints, key=lambda x: x["updated_at"], reverse=True)[:50]}
        except (OSError, ValueError, subprocess.SubprocessError):
            remote = {"reachable": False, "checkpoints": []}
        result = {"source": "Hermes Smith / Iris Pi worker records",
                  "atlas": remote, "workers": _workers()}
        _cache = (time.monotonic(), result)
        return result


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Smith Code Status</title><style>
body{background:#101820;color:#edf3f8;font:16px system-ui;margin:24px;line-height:1.5}
main{max-width:900px;margin:auto}section{background:#182632;border:1px solid #304555;border-radius:12px;padding:18px;margin:16px 0}
a{color:#83ceff}li{padding:7px;overflow-wrap:anywhere}small{color:#b8c6d3}
</style></head><body><main><h1>Smith Code Status</h1>
<p>Hermes Smith checkpoints and Pi coding workers. Read-only. Refreshes every 30 seconds.</p>
<section><h2>Hermes task checkpoints · Atlas</h2><p id="atlas">Loading…</p><ul id="tasks"></ul></section>
<section><h2>Pi coding workers · Iris</h2><p id="summary"></p><ul id="workers"></ul></section>
<p><a href="/agent-runs/legacy">Legacy Cloyd-Smith monitor</a> · <a href="/agent-runs/api/hermes-status">JSON status</a></p>
<script>
function fill(id, rows){const el=document.getElementById(id);el.replaceChildren();for(const row of rows){const li=document.createElement('li');li.textContent=row;el.append(li)}}
async function refresh(){try{const r=await fetch('/agent-runs/api/hermes-status',{cache:'no-store'});if(!r.ok)throw Error(r.status);const j=await r.json();
document.getElementById('atlas').textContent=j.atlas.reachable?(j.atlas.checkpoints.length?'Checkpoint files':'No checkpoint files found'):'Atlas unavailable';
fill('tasks',j.atlas.checkpoints.map(x=>x.name+' · '+new Date(x.updated_at*1000).toLocaleString()));
document.getElementById('summary').textContent=j.workers.length+' recent worker records';
fill('workers',j.workers.map(x=>x.job_id+' · '+x.state+' · iteration '+x.iteration));
}catch(e){document.getElementById('summary').textContent='Status unavailable: '+e.message}}
refresh();setInterval(refresh,30000);
</script></main></body></html>"""
