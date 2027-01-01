import asyncio,json,os,sqlite3,time
CONTENT='''import json,re
from urllib.parse import quote
import httpx
class Tools:
 async def search_images(self, query: str, count: int = 3, __event_emitter__=None) -> str:
  """Find real web photos and display them inline. Call when asked to show photos, pictures, or images. Use count for the requested number (default 3, maximum 6). For creating new images use image generation instead."""
  count=max(1,min(int(count),6)); selected=[];seen=set()
  async with httpx.AsyncClient(timeout=30,follow_redirects=True) as client:
   r=await client.get('http://lobe-searxng:8080/search',params={'q':query,'categories':'images','format':'json','safesearch':1});r.raise_for_status()
   for x in r.json().get('results',[]):
    if x.get('engine') not in ['bing images','flickr','openverse']:continue
    url=x.get('img_src','');url='https:'+url if url.startswith('//') else url
    if not url.startswith(('https://','http://')) or url in seen:continue
    seen.add(url)
    try:
     async with client.stream('GET',url,headers={'User-Agent':'Mozilla/5.0'}) as check:
      if check.status_code!=200 or not check.headers.get('content-type','').startswith('image/'):continue
    except Exception:continue
    selected.append({'title':re.sub(r'[\\[\\]\\n\\r]',' ',x.get('title') or query),'image_url':url,'source_url':x.get('url') or url})
    if len(selected)==count:break
  if not selected:return json.dumps({'ok':False,'error':'No reachable photos returned. Do not invent image URLs.'})
  markdown='\\n\\n'.join('!['+x['title']+']('+quote(x['image_url'],safe=':/?=&%#@+~')+')\\n[Source]('+quote(x['source_url'],safe=':/?=&%#@+~')+')' for x in selected)
  if __event_emitter__:await __event_emitter__({'type':'message','data':{'content':'\\n\\n'+markdown+'\\n\\n'}})
  return json.dumps({'ok':True,'displayed_inline':bool(__event_emitter__),'count':len(selected),'markdown':markdown,'instruction':'If displayed_inline is false, include the markdown in your reply. Otherwise the images are already shown; do not duplicate them.'})
'''
async def main():
 owner = os.environ.get('OPENWEBUI_USER_ID', '').strip()
 if not owner:
     raise SystemExit('OPENWEBUI_USER_ID is required; no changes made.')
 from open_webui.models.tools import ToolForm,ToolMeta,Tools
 from open_webui.utils.plugin import load_tool_module_by_id
 from open_webui.utils.tools import get_tool_specs
 obj,manifest,module=await load_tool_module_by_id('image_search',content=CONTENT);specs=get_tool_specs(obj)
 if await Tools.get_tool_by_id('image_search'):await Tools.update_tool_by_id('image_search',{'content':CONTENT,'specs':specs},module=module)
 else:await Tools.insert_new_tool(owner,ToolForm(id='image_search',name='Photo Search',content=CONTENT,meta=ToolMeta(description='Find real photos and display inline.',manifest=manifest,has_user_valves=False),access_grants=[]),specs,module=module)
 c=sqlite3.connect('/app/backend/data/webui.db')
 for mid in ['agent/cloyd-gibbler','agent/freyja']:
  m,p=c.execute('select meta,params from model where id=?',(mid,)).fetchone();m=json.loads(m);p=json.loads(p)
  if 'image_search' not in m['toolIds']:m['toolIds'].append('image_search')
  note='When asked to show photos, call search_images and display the requested number inline. Do not ask permission to search. For creating images use image generation.'
  if note not in p['system']:p['system']+='\n'+note
  c.execute('update model set meta=?,params=?,updated_at=? where id=?',(json.dumps(m),json.dumps(p),int(time.time()),mid))
 c.commit();print('INSTALLED',flush=True)
 events=[]
 async def emit(e):events.append(e)
 d=json.loads(await obj.search_images('Cancun Mexico beach',3,__event_emitter__=emit));print('CHECK',{'ok':d.get('ok'),'count':d.get('count'),'events':len(events)},flush=True)
if __name__ == '__main__':
 asyncio.run(main())
