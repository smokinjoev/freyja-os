import json,os,time,urllib.request
from pathlib import Path
import jwt

owner = os.environ.get('OPENWEBUI_USER_ID', '').strip()
if not owner:
    raise SystemExit('OPENWEBUI_USER_ID is required; no changes made.')

os.umask(0o077)
headers={'Authorization':'Bearer '+jwt.encode({'id':owner,'exp':int(time.time())+7200},os.environ['WEBUI_SECRET_KEY'],algorithm='HS256'),'Content-Type':'application/json'}
checks=[('photos-verified', 'Find three actual public web photos of Cancun beaches and display all three with source credits. Follow your photo delivery procedure. Verify the exact selected URLs return successful image responses using terminal before embedding; replace unavailable results and do not abbreviate URLs. Do not generate these photos.'), ('generation', 'Acceptance check: generate one small image of a cedar tree beside a lake using the existing local media skill. Save and display the returned relative image URL. Do not search for an existing image. Actually use the local generator; do not invent a URL.'), ('coding', 'Read-only acceptance check: use the shared Core OpenCode status tool to verify that the coding service is accessible. Report just whether the call succeeded; do not submit, resume, stop or modify any coding project.'), ('publication', 'For this delivery acceptance check, obtain three real public Cancun beach photos using search and your family-local-media photo delivery procedure. Save only the requested verified image bytes to the existing published directory with unique filenames. Display all three using relative /static/neo/ URLs with source-page credits. Do not generate images or change any services. Actually fetch the image bytes and verify the files before replying.')]
if os.environ.get("CHECK_ONLY"):
    checks=[x for x in checks if x[0]==os.environ["CHECK_ONLY"]]

rows=[]
for name,prompt in checks:
 start=time.time()
 req=urllib.request.Request('http://127.0.0.1:8080/api/chat/completions',data=json.dumps({'model':'freyja','stream':False,'messages':[{'role':'user','content':prompt}]}).encode(),headers=headers)
 try:
  with urllib.request.urlopen(req,timeout=900) as r:d=json.load(r)
  row={'check':name,'seconds':round(time.time()-start,1),'answer':d.get('choices',[{}])[0].get('message',{}).get('content','')}
 except Exception as e:row={'check':name,'error':str(e),'seconds':round(time.time()-start,1)}
 rows.append(row)
 filename='freyja-'+os.environ['CHECK_ONLY']+'.json' if os.environ.get('CHECK_ONLY') else 'freyja-media-coding.json'
 (Path('/app/backend/data/backups/hermes-family-migration')/filename).write_text(json.dumps(rows,indent=2))
 print(json.dumps(row),flush=True)
