#!/usr/bin/env python3
"""Update only Open WebUI, preserving live settings and a stopped-volume backup."""
import subprocess as s,json,pathlib,tempfile,os,datetime
name='freyja-open-webui-atlas-open-webui-1'
root=pathlib.Path('/home/joe/freyja-os')
def run(*args): return s.run(args,check=True)
def inspect(): return json.loads(s.check_output(['docker','inspect',name]))[0]
c=inspect(); stamp=datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
b=pathlib.Path.home()/'.local/state/openwebui-backups'/stamp
b.mkdir(parents=True,mode=0o700); os.chmod(b,0o700)
(b/'container.json').write_text(json.dumps(c)); os.chmod(b/'container.json',0o600)
image=c['Config']['Image']; run('docker','tag',c['Image'],'openwebui-rollback:'+stamp)
run('docker','pull',image)
new=json.loads(s.check_output(['docker','image','inspect',image]))[0]['Id']
if new==c['Image']:
 print('Already on the latest image for '+image); raise SystemExit(0)
env=dict(x.split('=',1) for x in c['Config']['Env'])
port=c['HostConfig']['PortBindings']['8080/tcp'][0]
values=dict(env,OPEN_WEBUI_BIND_IP=port['HostIp'],OPEN_WEBUI_HOST_PORT=port['HostPort'])
values['TERMINALS_API_KEY']=json.loads(env['TERMINAL_SERVER_CONNECTIONS'])[0]['key']
for m in c['Mounts']:
 if m['Destination']=='/app/musicgen-model-cache': values['OPEN_WEBUI_MUSICGEN_CACHE_PATH']=m['Source']
with tempfile.TemporaryDirectory() as td:
 p=pathlib.Path(td); ep=p/'runtime.env'; override=p/'override.json'
 ep.write_text('\n'.join(k+"='"+v.replace("'","\\'")+"'" for k,v in values.items())); ep.chmod(0o600)
 override.write_text(json.dumps({'services':{'open-webui':{'environment':env}}})); override.chmod(0o600)
 cmd=['docker','compose','--env-file',str(ep),'-f',str(root/'deploy/compose/open-webui/compose.yaml'),'-f',str(override)]
 s.run(cmd+['config','--quiet'],check=True)
 run('docker','stop',name)
 try: run('docker','cp',name+':/app/backend/data',str(b/'data'))
 except BaseException:
  run('docker','start',name)
  raise
 s.run(cmd+['up','-d','--no-deps','--force-recreate','--wait','--wait-timeout','180','open-webui'],check=True)
print('Updated image:',new,'Backup:',b,'Rollback image: openwebui-rollback:'+stamp)
