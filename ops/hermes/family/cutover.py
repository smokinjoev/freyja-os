"""Point both existing frontends at stock Hermes profile endpoints.

Keeps existing family chat histories and LibreChat agent ids. Retires Neo and
the old OpenWebUI presets instead of deleting their historical data.
"""
from pathlib import Path
import copy
import json
import os
import subprocess
import time
import uuid

import yaml

owner = os.environ.get('OPENWEBUI_USER_ID', '').strip()
if not owner:
    raise SystemExit('OPENWEBUI_USER_ID is required; no changes made.')

ROOT = Path('/home/joe/hermes-family')
plans = json.loads((ROOT / 'agents.private.json').read_text())
status = json.loads((ROOT / 'migration-status.json').read_text())
backup = Path(status['backup'])
private = backup / 'frontend-plan.private.json'
private.write_text(json.dumps(plans)); private.chmod(0o600)
subprocess.run(['docker', 'cp', str(private), 'freyja-open-webui-atlas-open-webui-1:/tmp/hermes-family-plan.json'], check=True)
code = r'''
import copy,json,os,sqlite3,time,uuid
owner=os.environ.get("OPENWEBUI_USER_ID", "").strip()
if not owner: raise SystemExit("OPENWEBUI_USER_ID is required; no changes made.")
c=sqlite3.connect('/app/backend/data/webui.db');c.row_factory=sqlite3.Row
plans=json.load(open('/tmp/hermes-family-plan.json'));now=int(time.time())
oldmap={a['old_model']:a['model'] for a in plans}
if not c.execute('select id from user where id=?',(owner,)).fetchone():
 raise SystemExit('OPENWEBUI_USER_ID does not identify an existing account; no database updates made.')
template=dict(c.execute('select * from model where id=?',('neo',)).fetchone())
grants={a['model']:[dict(r) for r in c.execute('select * from access_grant where resource_type=? and resource_id=?',('model',a['old_model']))] for a in plans}
# The six Hermes endpoints are the normal chat model inventory.
c.execute('update model set is_active=0')
for a in plans:
 row=copy.deepcopy(template);row.update(id=a['model'],name=a['name'],user_id=owner,base_model_id=None,params='{}',is_active=1,created_at=now,updated_at=now)
 meta=json.loads(row['meta']);meta['description']=a['name']+' — persistent Hermes agent on Atlas';meta['toolIds']=[]
 row['meta']=json.dumps(meta)
 c.execute('insert or replace into model ('+','.join(row)+') values ('+','.join('?' for _ in row)+')',list(row.values()))
 c.execute('delete from access_grant where resource_type=? and resource_id=?',('model',a['model']))
 allowed={(g['principal_type'],g['principal_id'],g['permission']) for g in grants[a['model']]};allowed.add(('user',owner,'read'))
 for kind,principal,permission in allowed:
  c.execute('insert into access_grant(id,resource_type,resource_id,principal_type,principal_id,permission,created_at) values(?,?,?,?,?,?,?)',(str(uuid.uuid4()),'model',a['model'],kind,principal,permission,now))
for key,value in {
 'openai.api_base_urls':[a['base_url'] for a in plans],
 'openai.api_keys':[a['api_key'] for a in plans],
 'openai.api_configs':{str(i):{'enable':True,'model_ids':[a['model']]} for i,a in enumerate(plans)},
 'openai.enable':True,'ollama.enable':False,'ui.default_models':'freyja',
}.items():
 c.execute('insert into config(key,value,updated_at) values(?,?,?) on conflict(key) do update set value=excluded.value,updated_at=excluded.updated_at',(key,json.dumps(value),now))
remapped=0
for row in c.execute('select id,chat from chat').fetchall():
 chat=json.loads(row['chat']);models=chat.get('models',[])
 if 'neo' in models:
  c.execute('update chat set archived=1 where id=?',(row['id'],));continue
 if not any(m in oldmap for m in models):continue
 chat['models']=[oldmap.get(m,m) for m in models]
 for m in chat.get('history',{}).get('messages',{}).values():
  if m.get('model') in oldmap:m['model']=oldmap[m['model']]
 for m in chat.get('messages',[]):
  if m.get('model') in oldmap:m['model']=oldmap[m['model']]
 c.execute('update chat set chat=? where id=?',(json.dumps(chat),row['id']));remapped+=1
for row in c.execute('select id,settings from user').fetchall():
 settings=json.loads(row['settings'] or '{}') or {};ui=settings.get('ui') or {};settings['ui']=ui
 ui['memory']=False
 if ui.get('webSearch')=='always':ui['webSearch']='off'
 if 'models' in ui:ui['models']=[oldmap.get(m,'freyja' if m=='neo' else m) for m in ui['models']]
 direct=ui.get('directConnections') or {};urls=direct.get('OPENAI_API_BASE_URLS') or [];configs=direct.get('OPENAI_API_CONFIGS') or {}
 for i,url in enumerate(urls):
  if ':3939' in url:configs.setdefault(str(i),{})['enable']=False
 c.execute('update user set settings=? where id=?',(json.dumps(settings),row['id']))
c.commit();print(json.dumps({'openweb_models':len(plans),'histories_remapped':remapped}))
'''
result = subprocess.run(['docker', 'exec', '-i', '-e', 'OPENWEBUI_USER_ID', 'freyja-open-webui-atlas-open-webui-1', 'python', '-'], input=code, text=True, capture_output=True)
if result.returncode:
    raise RuntimeError(result.stderr)
print(result.stdout.strip())
subprocess.run(['docker', 'exec', 'freyja-open-webui-atlas-open-webui-1', 'rm', '-f', '/tmp/hermes-family-plan.json'], check=True)

path = Path('/home/joe/librechat/librechat.yaml')
config = yaml.safe_load(path.read_text())
old = config.get('endpoints', {}).get('custom', [])
config.setdefault('endpoints', {})['custom'] = [x for x in old if x.get('name') not in ['Nexus', 'Hermes Neo'] and not x.get('name', '').startswith('Hermes ')]
envpath = Path('/home/joe/librechat/.env')
lines = [s for s in envpath.read_text().splitlines() if not s.startswith('HERMES_NEO_API_KEY=') and not s.startswith('HERMES_FAMILY_')]
for a in plans:
 key = 'HERMES_FAMILY_' + a['slug'].upper() + '_API_KEY'
 lines.append(key + '=' + a['api_key'])
 config['endpoints']['custom'].append({'name': 'Hermes ' + a['name'], 'apiKey': '${' + key + '}', 'baseURL': a['base_url'], 'models': {'default': [a['model']], 'fetch': False}, 'titleConvo': False, 'summarize': False, 'modelDisplayLabel': a['name']})
config['mcpServers'] = {k: v for k,v in config.get('mcpServers', {}).items() if not k.startswith('freyja-core-')}
if not config['mcpServers']:
    config.pop('mcpServers'); config.pop('mcpSettings', None)
path.write_text(yaml.safe_dump(config, sort_keys=False, allow_unicode=True))
envpath.write_text('\n'.join(lines) + '\n'); envpath.chmod(0o600)

updates = []
for a in plans:
    updates.append({'id': a['libre_id'], 'name': a['name'], 'provider': 'Hermes ' + a['name'], 'model': a['model'], 'instructions': '', 'tools': [], 'mcpServerNames': [], 'tool_resources': {}, 'edges': [], 'model_parameters': {'maxContextTokens': 65536}})
# Stage the data in the Mongo container so no credentials enter command arguments.
data = ROOT / 'libre-agent-updates.json'
data.write_text(json.dumps(updates)); data.chmod(0o600)
subprocess.run(['docker', 'cp', str(data), 'chat-mongodb:/tmp/hermes-family-agents.json'], check=True)
mongo = r'''
const fs=require('fs');const updates=JSON.parse(fs.readFileSync('/tmp/hermes-family-agents.json','utf8'));
const template=db.agents.findOne({id:'agent_neo_hermes'})||db.agents.findOne({id:'agent_nexus_freyja'});
for(const change of updates){
 let found=db.agents.findOne({id:change.id});
 if(!found){found={...template};delete found._id;found.id=change.id;found.versions=[];found.createdAt=new Date();db.agents.insertOne({...found,...change,updatedAt:new Date()});}
 else db.agents.updateOne({id:change.id},{$set:{...change,updatedAt:new Date()}});
}
db.conversations.updateMany({agent_id:{$in:['agent_neo_hermes','Hermes Neo__neo___Neo (Hermes Pilot)']}},{$set:{isArchived:true}});
db.agents.deleteOne({id:'agent_neo_hermes'});
print(JSON.stringify({libre_agents:db.agents.countDocuments({}),hermes_agents:db.agents.countDocuments({provider:{$regex:'^Hermes '}})}));
'''
result = subprocess.run(['docker', 'exec', 'chat-mongodb', 'mongosh', 'LibreChat', '--quiet', '--eval', mongo], capture_output=True, text=True, check=True)
print(result.stdout.strip())
subprocess.run(['docker', 'exec', 'chat-mongodb', 'rm', '-f', '/tmp/hermes-family-agents.json'], check=True)
status['stage'] = 'frontends-configured'
status['frontends'] = {'openweb_models': [a['model'] for a in plans], 'libre_agents': [a['libre_id'] for a in plans]}
(ROOT / 'migration-status.json').write_text(json.dumps(status, indent=2))
