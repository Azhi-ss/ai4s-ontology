'use strict';
const $=(q,root=document)=>root.querySelector(q);
const csrf=$('meta[name="csrf-token"]').content;
let ontology=null;
const statusNames={uploaded:'已上传',prepared:'预览已保存',queued:'排队中',running:'处理中',processing:'处理中',failed:'失败',interrupted:'任务中断',cancelled:'已停止',cancelling:'正在停止',paused:'已暂停',completed:'提取与索引完成',completed_with_pending_sync:'本地已保存 · 同步待重试',pending:'待同步',done:'已同步',ready:'已准备',review_required:'待核'};
function node(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=String(text);if(cls)n.className=cls;return n;}
function clear(n){n.replaceChildren();return n;}
function toast(text){const n=$('#toast');n.textContent=text;n.hidden=false;setTimeout(()=>n.hidden=true,4500);}
async function api(url,options={}){const opts={...options,headers:{'X-CSRF-Token':csrf,...(options.headers||{})}};if(options.body&&!(options.body instanceof FormData)){opts.body=JSON.stringify(options.body);opts.headers['Content-Type']='application/json';}const res=await fetch(url,opts);let data;try{data=await res.json();}catch{throw Error('服务器未返回可读结果');}if(!res.ok)throw Error(data.error||'请求失败');return data;}
function badge(state){return node('span',statusNames[state]||state,'badge '+state);}
function empty(container,text){clear(container).append(node('div',text,'empty'));}
function table(container,headers,rows){clear(container);if(!rows.length){empty(container,'暂无记录。');return;}const t=node('table'),thead=node('thead'),tr=node('tr');headers.forEach(h=>tr.append(node('th',h)));thead.append(tr);t.append(thead);const tbody=node('tbody');rows.forEach(values=>{const r=node('tr');values.forEach(v=>{const c=node('td');c.append(v instanceof Node?v:document.createTextNode(v==null?'—':String(v)));r.append(c);});tbody.append(r);});t.append(tbody);container.append(t);}
function details(title,text){const d=node('details'),s=node('summary',title);d.append(s,node('pre',text));return d;}
function typeName(code){const all=[...(ontology?.entity_types||[]),...(ontology?.relation_types||[]),...(ontology?.properties||[])];return all.find(x=>x.code===code)?.name||code;}
function safeJSON(text){try{return JSON.parse(text);}catch{return text;}}
async function loadSchema(){ontology=await api('/api/schema');}

async function workbench(){
 let kb=localStorage.getItem('steel-kb')||'steel-default';
 const bases=await api('/api/knowledge-bases');const select=$('#kb-select');bases.forEach(b=>{const o=node('option',b.name);o.value=b.id;select.append(o);});if(!bases.some(b=>b.id===kb))kb=bases[0].id;select.value=kb;
 async function refresh(){
  const [stats,docs,health]=await Promise.all([api('/api/stats?kb='+encodeURIComponent(kb)),api('/api/documents?kb='+encodeURIComponent(kb)),api('/api/health')]);
  const labels=['documents','chunks','entities','relations','numeric_facts','reviews'];document.querySelectorAll('#stats strong').forEach((n,i)=>n.textContent=stats[labels[i]]);
  const line=clear($('#service-line'));line.append(document.createTextNode(`本体 v${health.ontology_version} · ${health.ontology_counts.classes} 类实体 / ${health.ontology_counts.object_properties} 类关系 / ${health.ontology_counts.data_properties} 类属性。 `));
  if(!health.deepseek_configured||!health.neo4j_configured){const a=node('a','先配置提取服务与数据库 →');a.href='/settings';line.append(a);}else line.append(document.createTextNode('账户已配置，可在服务配置页测试连通性。'));
  if(!docs.length){empty($('#documents'),'当前知识库还没有文档。添加资料后，可在这里查看解析和提取进度。');return;}
  table($('#documents'),['资料名称','状态','添加时间','操作'],docs.map(d=>{const a=node('a',d.filename);a.href='/documents/'+d.id+'?kb='+encodeURIComponent(kb);const open=node('a','查看文档 →');open.href=a.href;return[a,badge(d.status),new Date(d.created_at).toLocaleString(),open];}));
 }
 select.addEventListener('change',async()=>{kb=select.value;localStorage.setItem('steel-kb',kb);try{await refresh();}catch(e){toast(e.message);}});
 $('#refresh-library').addEventListener('click',()=>refresh().catch(e=>toast(e.message)));
 $('#create-kb').addEventListener('click',async()=>{const name=prompt('新知识库名称');if(!name)return;try{const result=await api('/api/knowledge-bases',{method:'POST',body:{name}});localStorage.setItem('steel-kb',result.id);location.reload();}catch(e){toast(e.message);}});
 const fileInput=$('#file-input'),drop=$('.dropzone');fileInput.addEventListener('change',()=>$('#file-label').textContent=fileInput.files[0]?.name||'选择或拖入一份文档');
 drop.addEventListener('dragover',e=>e.preventDefault());drop.addEventListener('drop',e=>{e.preventDefault();if(e.dataTransfer.files.length){fileInput.files=e.dataTransfer.files;fileInput.dispatchEvent(new Event('change'));}});
 $('#upload-form').addEventListener('submit',async e=>{e.preventDefault();const button=$('button[type=submit]',e.target);button.disabled=true;$('#upload-error').textContent='';try{const form=new FormData(e.target);form.append('kb',kb);const result=await api('/api/documents',{method:'POST',body:form});location.href='/documents/'+result.id+'?kb='+encodeURIComponent(kb);}catch(error){$('#upload-error').textContent=error.message;}finally{button.disabled=false;}});
 $('#view-prompts').addEventListener('click',async()=>{try{const p=await api('/api/prompts');$('#prompt-content').textContent=p.extraction+'\n\n【视觉转录】\n'+p.vision;$('#prompt-dialog').showModal();}catch(e){toast(e.message);}});$('#close-prompts').addEventListener('click',()=>$('#prompt-dialog').close());
 await refresh();
}

async function documentPage(){
 await loadSchema();const root=$('#document-root'),doc=root.dataset.document,kb=root.dataset.kb;let latestJob=null,poll=null,sourceSignature='';
 const health=await api('/api/health');if(!health.deepseek_configured){const note=$('#document-service-note');note.hidden=false;note.append(document.createTextNode('解析预览无需密钥；视觉转录和本体提取需要先配置 DeepSeek。 '));const link=node('a','前往服务配置 →');link.href='/settings';note.append(link);}
 const query='?kb='+encodeURIComponent(kb);
 function activate(tab){document.querySelectorAll('[data-tab]').forEach(b=>b.setAttribute('aria-selected',b.dataset.tab===tab?'true':'false'));document.querySelectorAll('[data-panel]').forEach(p=>p.hidden=p.dataset.panel!==tab);}
 document.querySelectorAll('[data-tab]').forEach(b=>b.addEventListener('click',()=>activate(b.dataset.tab)));
 function chunkCard(c){const card=node('article',undefined,'source-card');card.dataset.chunk=c.id;card.append(node('h3','切片 '+(c.ordinal+1)+' · '+c.chapter),node('div',c.id+' · '+c.text.length+'字符','meta'),node('pre',c.text));const locs=(c.segments||[]).map(s=>JSON.stringify(s.locator));card.append(details('查看来源位置',[...new Set(locs)].join('\n')));return card;}
 async function sourceLink(cid){activate('source');let card=[...document.querySelectorAll('[data-chunk]')].find(n=>n.dataset.chunk===cid);if(!card){const c=await api('/api/chunks/'+cid+query);card=chunkCard(c);$('#chunk-list').prepend(card);}card.scrollIntoView({behavior:matchMedia('(prefers-reduced-motion:reduce)').matches?'auto':'smooth',block:'center'});card.style.borderColor='#ac4d2b';}
 function evidenceCell(rows){const wrap=node('div');rows.slice(0,3).forEach(r=>{wrap.append(node('p',r.quote));const b=node('button','定位切片','text-button');b.addEventListener('click',()=>sourceLink(r.chunk_id).catch(e=>toast(e.message)));wrap.append(b);});return wrap;}
 async function refresh(){
  const d=await api('/api/documents/'+doc+'/detail'+query),job=d.jobs[0];latestJob=job?.id;
  const active=job&&['queued','running','cancelling'].includes(job.state);
  $('#job-state').replaceWith(Object.assign(badge(job?.state||d.document.status),{id:'job-state'}));$('#job-phase').textContent=job?.phase||'尚未启动任务';$('#job-count').textContent=job?.total?`${job.done} / ${job.total}`:'';$('#job-error').textContent=job?.error||'';
  const progress=$('#job-progress');progress.hidden=!job?.total;if(job?.total){progress.max=job.total;progress.value=job.done;}
  $('#cancel-job').hidden=!active||job.state==='cancelling';document.querySelectorAll('[data-job-mode]').forEach(b=>b.disabled=Boolean(active)||(b.dataset.jobMode==='full'&&!health.deepseek_configured));
  clear($('#sync-status'));d.sync.forEach(s=>{const n=node('span',(s.target==='neo4j'?'Neo4j':'Zvec')+'：'+(statusNames[s.state]||s.state));if(s.error)n.append(node('span',' · '+s.error,'error'));$('#sync-status').append(n);});
  $('#document-counts').textContent=`${d.totals.chunks} 切片 · ${d.totals.entities} 实体 · ${d.totals.relations} 关系 · ${d.totals.numeric_facts} 指标 · ${d.totals.reviews} 待核`;
  const signature=JSON.stringify([d.chunks.map(c=>c.id),d.assets.map(a=>[a.id,a.status])]);
  if(signature!==sourceSignature){sourceSignature=signature;clear($('#asset-list'));clear($('#chunk-list'));
   if(!d.assets.length)empty($('#asset-list'),'点击“解析预览”，先保存正文与图像区域。');
   d.assets.forEach(a=>{const card=node('article',undefined,'source-card');card.append(node('h3','区域 '+(a.ordinal+1)+' · '+(a.kind==='visual'?'视觉区域':'代码解析正文')),node('div',JSON.stringify(a.locator),'meta'),(a.status==='pending'?node('span','待视觉识别','badge pending'):badge(a.status)));if(a.kind==='visual'){const img=node('img');img.src='/api/assets/'+a.id+'/image'+query;img.loading='lazy';img.alt='原始文档区域 '+(a.ordinal+1);card.append(img);}if(a.text)card.append(node('pre',a.text));if(a.error)card.append(node('p',a.error,'error'));$('#asset-list').append(card);});
   if(!d.chunks.length)empty($('#chunk-list'),'尚无可用正文切片。图像区域将在视觉识别完成后切片。');else d.chunks.forEach(c=>$('#chunk-list').append(chunkCard(c)));
  }
  table($('#entity-list'),['实体','类型','解释与属性','来源证据'],d.entities.map(e=>{const props=node('div',e.description);d.attributes.filter(a=>a.entity_id===e.id).forEach(a=>props.append(node('p',typeName(a.property)+'：'+JSON.stringify(safeJSON(a.value_json)))));return[e.name,typeName(e.type),props,evidenceCell(d.mentions.filter(m=>m.entity_id===e.id))];}));
  table($('#relation-list'),['起点','关系','终点','限定信息','证据'],d.relations.map(r=>[r.source_name,typeName(r.type),r.target_name,r.qualifiers==='{}'?'—':r.qualifiers,evidenceCell(d.relation_evidence.filter(e=>e.relation_id===r.id))]));
  table($('#metric-list'),['对象／指标','原始数值','单位／基准','条件','证据'],d.numeric_facts.map(m=>[m.subject_name+' / '+m.metric_label,m.value_text,(m.unit||'未报告单位')+' / '+m.basis,m.conditions,evidenceCell([m])]));
  clear($('#review-list'));if(!d.reviews.length)empty($('#review-list'),'暂无待核记录。任务完成后，这里会列出未接受的候选及原因。');d.reviews.forEach(r=>{const card=node('article',undefined,'source-card');card.append(node('h3',r.kind),node('p',r.reason),details('候选原始内容',JSON.stringify(safeJSON(r.candidate),null,2)));$('#review-list').append(card);});
  if(active&&!poll)poll=setInterval(()=>refresh().catch(e=>toast(e.message)),2000);if(!active&&poll){clearInterval(poll);poll=null;}
 }
 document.querySelectorAll('[data-job-mode]').forEach(b=>b.addEventListener('click',async()=>{b.disabled=true;try{await api('/api/documents/'+doc+'/jobs',{method:'POST',body:{kb,mode:b.dataset.jobMode}});toast('任务已提交');await refresh();}catch(e){toast(e.message);b.disabled=false;}}));
 $('#cancel-job').addEventListener('click',async()=>{try{await api('/api/jobs/'+latestJob+'/cancel',{method:'POST',body:{kb}});toast('将在当前调用完成后停止');await refresh();}catch(e){toast(e.message);}});
 await refresh();
}

async function settingsPage(){
 const form=$('#settings-form'),settings=await api('/api/settings');
 for(const input of form.querySelectorAll('input,select')){if(input.type==='password'){input.placeholder=settings[input.name+'_configured']?'已配置，留空保留':'尚未配置';}else if(settings[input.name]!==undefined)input.value=settings[input.name];}
 async function save(){const body={};for(const input of form.querySelectorAll('input,select'))body[input.name]=input.type==='number'?Number(input.value):input.value;const out=await api('/api/settings',{method:'POST',body});for(const input of form.querySelectorAll('input[type=password]')){input.value='';input.placeholder=out[input.name+'_configured']?'已配置，留空保留':'尚未配置';}return out;}
 form.addEventListener('submit',async e=>{e.preventDefault();const button=$('button[type=submit]',form);button.disabled=true;$('#settings-error').textContent='';try{await save();toast('配置已保存');}catch(e){$('#settings-error').textContent=e.message;}finally{button.disabled=false;}});
 document.querySelectorAll('.test-service').forEach(b=>b.addEventListener('click',async()=>{b.disabled=true;const out=$('[data-test-result="'+b.dataset.service+'"]');out.textContent='正在测试，请稍候…';try{await save();const r=await api('/api/services/test',{method:'POST',body:{service:b.dataset.service}});if(r.models)out.textContent='连接成功。可用模型：'+r.models.map(m=>m.id).join('、');else out.textContent='连接成功。'+(r.dimension?'向量维度 '+r.dimension:'数据库 '+r.database);}catch(e){out.textContent=e.message;}finally{b.disabled=false;}}));
}
document.addEventListener('DOMContentLoaded',()=>{const page=document.body.dataset.page;const start=page==='workbench'?workbench:page==='settings'?settingsPage:documentPage;start().catch(e=>toast(e.message));});
