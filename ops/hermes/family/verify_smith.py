"""Prove that Smith can recover OpenWebUI through independent terminal access.

Always restores the frontend, including on test failure. No image upgrade occurs.
"""
from pathlib import Path
import json
import subprocess
import time
import urllib.request

ROOT=Path('/home/joe/hermes-family')
CONTAINER='freyja-open-webui-atlas-open-webui-1'
query=ROOT/'smith-recovery-query.txt'
query.write_text('Maintenance verification from your independent terminal: use terminal tools on Atlas to run hostname and inspect the State.Status of Docker container freyja-open-webui-atlas-open-webui-1. If the container is stopped, start it with docker start, then verify its status. Report actual results briefly. Do not update images, packages, or configuration, and do not restart Hermes. Do not search the web or send messages.')
report={'test':'Smith terminal recovery while OpenWebUI is stopped','started_at':time.time()}
try:
    subprocess.run(['docker','stop',CONTAINER],check=True,capture_output=True,timeout=60)
    report['initial_state']=subprocess.check_output(['docker','inspect',CONTAINER,'--format','{{.State.Status}}'],text=True).strip()
    with urllib.request.urlopen('http://100.119.235.114:8650/health',timeout=10) as response:
        report['hermes_alive_with_frontend_stopped']=response.status==200
    result=subprocess.run(['/home/joe/.local/bin/smith','chat','--cli','--oneshot','-Q','--yolo','--max-turns','8','--run-budget','180','--query-file',str(query)],capture_output=True,text=True,timeout=240)
    (ROOT/'smith-terminal-test.stdout').write_text(result.stdout)
    (ROOT/'smith-terminal-test.stderr').write_text(result.stderr)
    report['returncode']=result.returncode
    report['terminal_answer']=result.stdout[-5000:]
    report['state_after_smith']=subprocess.check_output(['docker','inspect',CONTAINER,'--format','{{.State.Status}}'],text=True).strip()
except Exception as error:
    report['error']=str(error)
finally:
    subprocess.run(['docker','start',CONTAINER],check=True,capture_output=True,timeout=60)
    report['seconds']=round(time.time()-report['started_at'],1)
    (ROOT/'smith-recovery-result.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report),flush=True)
