const owner=(process.env.LIBRECHAT_USER_ID||'').trim();
if(!owner)throw Error('LIBRECHAT_USER_ID is required; no changes made.');
const fs=require('fs'),jwt=require('jsonwebtoken'),crypto=require('crypto'),http=require('node:http');
const env=require('dotenv').parse(fs.readFileSync('/app/.env'));
const token=jwt.sign({id:owner},process.env.JWT_SECRET||env.JWT_SECRET,{expiresIn:'30m'});
const headers={Authorization:'Bearer '+token,'Content-Type':'application/json','User-Agent':'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36'};
(async()=>{
 const expected=process.env.ACCEPTANCE_MARKER;if(!expected)throw Error('Missing acceptance marker');
 const text='Cross-frontend memory acceptance check: what temporary synthetic acceptance marker is in your persistent personal memory? Return the exact marker and state that it is test data, not a household preference. Do not use session_search, browse, send mail or change devices. If there is no such marker, say so honestly.';
 const body={text,sender:'User',isCreatedByUser:true,parentMessageId:'00000000-0000-0000-0000-000000000000',conversationId:null,endpoint:'agents',provider:'Hermes Freyja',model:'agent_nexus_freyja',agent_id:'agent_nexus_freyja',messageId:crypto.randomUUID(),responseMessageId:crypto.randomUUID(),isTemporary:false};
 const response=await fetch('http://127.0.0.1:3080/api/agents/chat/agents',{method:'POST',headers,body:JSON.stringify(body)});
 const info=await response.json();if(!info.streamId)throw Error(JSON.stringify(info));console.log('LIBRE_MEMORY_CONVERSATION',info.conversationId);
 const data=await new Promise((resolve,reject)=>{const req=http.get('http://127.0.0.1:3080/api/agents/chat/stream/'+info.streamId,{headers},res=>{let s='';res.setEncoding('utf8');res.on('data',x=>s+=x);res.on('end',()=>resolve(s));res.on('error',reject)});req.setTimeout(900000,()=>req.destroy(Error('Timeout')));req.on('error',reject)});
 fs.writeFileSync('/app/uploads/freyja-crossfrontend-memory.sse',data);
 let final;for(const line of data.split('\n')){if(line.startsWith('data: ')){try{const d=JSON.parse(line.slice(6));if(d.final)final=d}catch{}}}
 const answer=final?.responseMessage?.content?.filter(c=>c.type==='text').map(c=>c.text).join('\n')||'';
 const result={conversation_id:info.conversationId,completed:!!final,marker_recalled:answer.includes(expected),answer};fs.writeFileSync('/app/uploads/freyja-crossfrontend-memory.json',JSON.stringify(result,null,2));console.log('LIBRE_MEMORY_RESULT',JSON.stringify(result));
})().catch(e=>{console.error('LIBRE_TEST_ERROR',e.message);process.exitCode=1});
