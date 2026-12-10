import json,hashlib,threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from .store import uid,stable,now,encode,decode
from .parsing import Parser
from .chunking import split_assets
from .provider import DeepSeek,EXTRACTION_SYSTEM,VISION_SYSTEM,ProviderError
from .validation import Validator,locate
from .integrations import Neo4jGraph,Embeddings,VectorIndex

class Cancelled(Exception):pass

class Services:
 def __init__(self,store,settings):self.store=store;self.settings=settings;self.lock=threading.RLock();self.cache={}
 def vector(self,cfg=None):
  cfg=cfg or self.settings.get();key=tuple(cfg[k]for k in ['embedding_model','embedding_local_path','embedding_device'])
  with self.lock:
   if key not in self.cache:self.cache[key]=VectorIndex(self.store,self.settings.root,Embeddings(cfg,self.settings.root))
   return self.cache[key]

class Pipeline:
 def __init__(self,store,settings,schema,services,provider_factory=DeepSeek):
  self.store=store;self.settings=settings;self.schema=schema;self.services=services;self.provider_factory=provider_factory
  self.executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='steelkg');self.lock=threading.RLock()
 def start(self,kb,doc,mode='full'):
  if mode not in ['full','prepare','sync']:raise ValueError('任务模式不合法')
  self.store.document(kb,doc)
  with self.lock:
   active=self.store.one("SELECT id FROM jobs WHERE document_id=? AND state IN ('queued','running','cancelling')",(doc,))
   if active:raise ValueError('该文档已有任务，请等待完成或停止后重试')
   cfg=self.settings.get();job=uid('job_');snapshot={k:v for k,v in cfg.items()if k not in ['deepseek_api_key','neo4j_password']};snapshot.update(mode=mode,ontology_sha256=self.schema.sha256)
   snapshot.update(extraction_prompt_sha256=hashlib.sha256(EXTRACTION_SYSTEM.encode()).hexdigest(),vision_prompt_sha256=hashlib.sha256(VISION_SYSTEM.encode()).hexdigest())
   self.store.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?)',(job,kb,doc,'queued','等待处理',0,0,None,now(),now(),encode(snapshot)))
   self.executor.submit(self.run,job,kb,doc,mode,cfg)
  return job
 def check_cancel(self,job):
  row=self.store.one('SELECT state FROM jobs WHERE id=?',(job,))
  if row and row['state']=='cancelling':raise Cancelled()
 def run(self,job,kb,doc,mode,cfg):
  try:
   if mode=='sync':self.sync(job,kb,doc,cfg);return
   document=self.store.document(kb,doc);self.store.execute("UPDATE documents SET status='processing' WHERE id=?",(doc,))
   self.store.progress(job,'解析与渲染')
   assets=self.store.rows('SELECT * FROM assets WHERE document_id=? ORDER BY ordinal',(doc,))
   if not assets:
    parsed=Parser(cfg,kb,doc,self.settings.root/'assets'/doc).parse(document['path'])
    with self.store.transaction()as c:
     for a in parsed:c.execute('INSERT INTO assets VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(a['id'],kb,doc,a['ordinal'],a['kind'],a['path'],encode(a['locator']),a['native_text'],encode(a['structured']),a['text'],a['status'],None,None))
    assets=self.store.rows('SELECT * FROM assets WHERE document_id=? ORDER BY ordinal',(doc,))
   self.check_cancel(job)
   if mode=='prepare':
    self.make_chunks(kb,doc,cfg,only_ready=True)
    self.store.execute("UPDATE jobs SET state='prepared',phase='解析预览已保存',updated_at=? WHERE id=?",(now(),job))
    self.store.execute("UPDATE documents SET status='prepared' WHERE id=?",(doc,));return
   provider=self.provider_factory(cfg)
   for i,asset in enumerate(assets):
    self.check_cancel(job);self.store.progress(job,'视觉识别与转录',i,len(assets))
    if asset['status']=='ready':continue
    loc=decode(asset['locator'],{});prompt='只转录当前图像区域。位置元数据：'+encode(loc)
    rid=uid('run_');self.store.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(rid,kb,doc,None,job,'vision',cfg['deepseek_vision_model'],stable(VISION_SYSTEM,prompt,asset['id']),None,None,None,now()))
    try:
     result,raw,usage=provider.json(VISION_SYSTEM,prompt,[asset['path']],cfg['deepseek_vision_model'])
     text=result.get('text')
     if not isinstance(text,str):raise ProviderError('视觉识别未返回text字段')
     confidence=float(result.get('confidence',0))
     if not 0<=confidence<=1:raise ProviderError('视觉转录置信度无效')
     # Preserve deterministic table cells separately from the model transcription.
     combined={'source_structure':decode(asset['structured'],{}),'vision':result}
     self.store.execute("UPDATE assets SET text=?,structured=?,status='ready',confidence=?,error=NULL WHERE id=?",(text,encode(combined),confidence,asset['id']))
     self.store.execute('UPDATE runs SET raw_response=?,usage=? WHERE id=?',(raw,encode(usage),rid))
     if result.get('warnings')or confidence<cfg['confidence_threshold']or loc.get('warning')or loc.get('formula_without_cache'):
      self.review(kb,doc,None,'transcription','图像/表格有转录缺口或待核事项',{'asset_id':asset['id'],'warnings':result.get('warnings',[]),'locator':loc,'confidence':confidence})
     if confidence<cfg['confidence_threshold']:
      self.store.execute("UPDATE assets SET status='review_required' WHERE id=?",(asset['id'],))
      raise ProviderError('图像转录置信度低于阈值，未将其作为已确认正文提取；可调整区域/模型后重试')
    except Exception as exc:
     message=self.safe_error(exc,cfg);self.store.execute("UPDATE assets SET status='failed',error=? WHERE id=?",(message,asset['id']))
     self.store.execute('UPDATE runs SET error=?,raw_response=COALESCE(?,raw_response),usage=COALESCE(?,usage) WHERE id=?',(message,getattr(exc,'raw',None),encode(getattr(exc,'usage',None))if getattr(exc,'usage',None)else None,rid));raise
   chunks=self.make_chunks(kb,doc,cfg)
   validator=Validator(self.store,self.schema,cfg['confidence_threshold'])
   for index,chunk in enumerate(chunks):
    self.check_cancel(job);self.store.progress(job,'本体提取与核验',index,len(chunks))
    if chunk['status']=='processed':continue
    catalog=self.memory(kb,doc,chunk,cfg);accepted=[];rejected=0
    passes=['primary','detail','relations']
    for pass_name in passes:
     self.check_cancel(job)
     if pass_name!='primary'and not accepted:continue
     if pass_name=='relations'and len(accepted)<2:continue
     context=self.bounded_catalog(catalog+accepted,cfg['memory_chars'])
     payload,rid=self.extract(provider,job,chunk,pass_name,context,cfg)
     if pass_name=='relations':
      if payload.get('entities'):self.review(kb,doc,chunk['id'],'relation_pass','关系复核阶段禁止新增实体',payload['entities'])
      payload['entities']=[];payload['numeric_facts']=[]
     verdict=validator.accept(payload,chunk,rid,[r['id']for r in context])
     accepted+=verdict['accepted_catalog'];rejected+=verdict['counts']['rejected']
     if payload.get('unresolved'):self.review(kb,doc,chunk['id'],'unresolved','模型报告未解决内容',payload['unresolved'])
    coverage=self.coverage(chunk)
    if int(cfg['max_gap_passes'])>0 and coverage<0.12 and len(chunk['text'])>250:
     context=self.bounded_catalog(catalog+accepted,cfg['memory_chars'])
     payload,rid=self.extract(provider,job,chunk,'gap',context,cfg)
     verdict=validator.accept(payload,chunk,rid,[r['id']for r in context]);accepted+=verdict['accepted_catalog'];rejected+=verdict['counts']['rejected']
     coverage=self.coverage(chunk)
     self.review(kb,doc,chunk['id'],'coverage','引文覆盖较低，补提取已执行一次；不表示原文每段都有图谱事实',{'quote_coverage':coverage})
    accepted=list({e['id']:e for e in accepted}.values())
    summary=encode({'chapter':chunk['chapter'],'entities':accepted[:30],'quote_coverage':coverage,'rejected':rejected})
    self.store.execute('INSERT OR REPLACE INTO checkpoints VALUES(?,?,?,?,?,?,?,?)',(stable(kb,doc,chunk['id']),kb,doc,chunk['id'],summary,encode([e['id']for e in accepted]),encode({'rejected':rejected,'quote_coverage':coverage}),now()))
    self.store.execute("UPDATE chunks SET status='processed' WHERE id=?",(chunk['id'],))
   self.sync(job,kb,doc,cfg)
  except Cancelled:
   self.store.execute("UPDATE jobs SET state='cancelled',phase='已停止，可续跑',updated_at=? WHERE id=?",(now(),job));self.store.execute("UPDATE documents SET status='paused' WHERE id=?",(doc,))
  except Exception as exc:
   self.store.execute("UPDATE jobs SET state='failed',error=?,updated_at=? WHERE id=?",(self.safe_error(exc,cfg),now(),job));self.store.execute("UPDATE documents SET status='failed' WHERE id=?",(doc,))
 def safe_error(self,exc,cfg):
  text=type(exc).__name__+': '+str(exc)
  for key in ['deepseek_api_key','neo4j_password']:
   if cfg.get(key):text=text.replace(cfg[key],'[已隐藏]')
  return text[:700]
 def review(self,kb,doc,cid,kind,reason,candidate):
  self.store.execute('INSERT OR IGNORE INTO reviews VALUES(?,?,?,?,?,?,?,?)',(stable(kb,doc,cid,kind,encode(candidate)),kb,doc,cid,kind,reason,encode(candidate),now()))
 def make_chunks(self,kb,doc,cfg,only_ready=False):
  existing=self.store.rows('SELECT * FROM chunks WHERE kb_id=? AND document_id=? ORDER BY ordinal',(kb,doc))
  # Preview chunks are regenerated before any extraction; committed chunks stay stable on resume.
  if existing and (not only_ready)and any(r['status']=='processed'for r in existing):return existing
  assets=self.store.rows("SELECT * FROM assets WHERE document_id=? AND kb_id=? AND status='ready' ORDER BY ordinal",(doc,kb))
  for a in assets:a['locator']=decode(a['locator'],{})
  chunks=split_assets(assets,kb,doc,int(cfg['chunk_chars']),int(cfg['chunk_overlap']))
  with self.store.transaction()as c:
   if existing:
    # A failed first chunk may already have accepted facts. Retain its IDs and text.
    has_evidence=c.execute('SELECT 1 FROM mentions WHERE document_id=? LIMIT 1',(doc,)).fetchone()
    if has_evidence:return existing
    c.execute('DELETE FROM chunks_fts WHERE id IN (SELECT id FROM chunks WHERE document_id=?)',(doc,));c.execute('DELETE FROM chunks WHERE document_id=?',(doc,))
   for ch in chunks:
    c.execute('INSERT INTO chunks VALUES(?,?,?,?,?,?,?,?,?)',(ch['id'],kb,doc,ch['ordinal'],ch['chapter'],ch['text'],encode(ch['segments']),hashlib.sha256(ch['text'].encode()).hexdigest(),'pending'))
    c.execute('INSERT INTO chunks_fts VALUES(?,?,?)',(ch['id'],kb,ch['text']))
  return self.store.rows('SELECT * FROM chunks WHERE kb_id=? AND document_id=? ORDER BY ordinal',(kb,doc))
 def bounded_catalog(self,rows,budget):
  out=[];seen=set();used=0
  for r in rows:
   if r['id']in seen:continue
   item={k:r[k]for k in ['id','name','type']};cost=len(encode(item))
   if used+cost>budget:break
   out.append(item);seen.add(r['id']);used+=cost
  return out
 def memory(self,kb,doc,chunk,cfg):
  # Exact source name matches are prioritized; no cross-KB or speculative fuzzy merge.
  rows=self.store.rows('SELECT DISTINCT e.id,e.name,e.type FROM entities e JOIN mentions m ON m.entity_id=e.id WHERE e.kb_id=? AND m.document_id=? ORDER BY e.created_at DESC LIMIT 160',(kb,doc))
  rows.sort(key=lambda r:(r['name']not in chunk['text']))
  return self.bounded_catalog(rows,cfg['memory_chars'])
 def extract(self,provider,job,chunk,pass_name,context,cfg):
  instructions={'primary':'广覆盖提取当前片段。','detail':'补充遗漏的定义、工艺阶段、设备、条件、取样、要求及细节连接；不能只提类别名称。','relations':'仅复核已提供实体目录中的有证据关系与方向，不新增实体或数值。','gap':'上一轮引文覆盖偏低，请检查遗漏段落与表格行。无可提事实可返回空数组，不能凑数量。'}
  schema_budget=cfg['prompt_chars']-len(EXTRACTION_SYSTEM)-len(chunk['text'])-len(encode(context))-2000
  checkpoints=self.store.rows('SELECT p.chunk_id,p.summary FROM checkpoints p JOIN chunks c ON c.id=p.chunk_id WHERE p.kb_id=? AND p.document_id=? AND c.ordinal<? ORDER BY c.ordinal DESC LIMIT 3',(chunk['kb_id'],chunk['document_id'],chunk['ordinal']))
  memory={'entities':context,'chapter_checkpoints':[]}
  for checkpoint in checkpoints:
   if len(encode(memory))+len(checkpoint['summary'])>cfg['memory_chars']:break
   memory['chapter_checkpoints'].append({'chunk_id':checkpoint['chunk_id'],'summary':decode(checkpoint['summary'],{})})
  schema_budget=cfg['prompt_chars']-len(EXTRACTION_SYSTEM)-len(chunk['text'])-len(encode(memory))-2000
  schema=self.schema.packet(chunk['text'],schema_budget)
  user='PASS: '+instructions[pass_name]+'\nONTOLOGY_JSON:\n'+schema+'\nMEMORY_JSON (不是证据):\n'+encode(memory)+'\nSOURCE_JSON:\n'+encode({'chunk_id':chunk['id'],'chapter':chunk['chapter'],'source':chunk['text']})
  if len(user)+len(EXTRACTION_SYSTEM)>cfg['prompt_chars']:raise ValueError('提示词超出预算，未发送超长请求')
  rid=uid('run_');self.store.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(rid,chunk['kb_id'],chunk['document_id'],chunk['id'],job,pass_name,cfg['deepseek_text_model'],hashlib.sha256((EXTRACTION_SYSTEM+'\n'+user).encode()).hexdigest(),None,None,None,now()))
  try:
   payload,raw,usage=provider.json(EXTRACTION_SYSTEM,user)
   self.store.execute('UPDATE runs SET raw_response=?,usage=? WHERE id=?',(raw,encode(usage),rid))
   for key in ['entities','relations','numeric_facts','schema_candidates','unresolved']:
    if key not in payload:payload[key]=[]
    if not isinstance(payload[key],list):raise ProviderError('模型输出字段'+key+'必须为数组')
   for key in ['entities','relations','numeric_facts']:
    if any(not isinstance(r,dict)for r in payload[key]):raise ProviderError('模型事实条目必须是对象')
   return payload,rid
  except Exception as exc:self.store.execute('UPDATE runs SET error=?,raw_response=COALESCE(?,raw_response),usage=COALESCE(?,usage) WHERE id=?',(self.safe_error(exc,cfg),getattr(exc,'raw',None),encode(getattr(exc,'usage',None))if getattr(exc,'usage',None)else None,rid));raise
 def coverage(self,chunk):
  spans=[]
  for table in ['mentions','relation_evidence','attributes','numeric_facts']:
   for r in self.store.rows(f'SELECT quote FROM {table} WHERE kb_id=? AND chunk_id=?',(chunk['kb_id'],chunk['id'])):
    try:_,a,b=locate(chunk['text'],r['quote']);spans.append((a,b))
    except ValueError:pass
  covered=0;last=0
  for a,b in sorted(spans):covered+=max(0,b-max(a,last));last=max(last,b)
  return round(covered/max(1,len(chunk['text'])),4)
 def sync(self,job,kb,doc,cfg):
  if not self.store.one('SELECT id FROM chunks WHERE document_id=? AND kb_id=?',(doc,kb)):raise ValueError('尚无切片，请先完成解析或提取')
  self.store.progress(job,'同步图谱与向量索引',0,2)
  for index,target in enumerate(['neo4j','zvec']):
   self.check_cancel(job);self.store.sync_state(kb,doc,target,'running')
   try:
    if target=='neo4j':Neo4jGraph(cfg,self.store).sync(kb,doc)
    else:self.services.vector(cfg).sync(kb,doc)
    self.store.sync_state(kb,doc,target,'done')
   except Exception as exc:self.store.sync_state(kb,doc,target,'pending',self.safe_error(exc,cfg))
   self.store.progress(job,'同步图谱与向量索引',index+1,2)
  pending=self.store.one("SELECT COUNT(*) n FROM sync_tasks WHERE document_id=? AND state<>'done'",(doc,))['n']
  incomplete=self.store.one("SELECT COUNT(*)n FROM chunks WHERE document_id=? AND status<>'processed'",(doc,))['n']or self.store.one("SELECT COUNT(*)n FROM assets WHERE document_id=? AND status<>'ready'",(doc,))['n']
  state='completed_with_pending_sync'if pending else'completed'
  if incomplete:
   self.store.execute("UPDATE jobs SET state='prepared',phase='已有切片索引已更新；文档识别或本体提取尚未完成',done=total,updated_at=? WHERE id=?",(now(),job))
   self.store.execute("UPDATE documents SET status='prepared' WHERE id=?",(doc,));return
  self.store.execute('UPDATE jobs SET state=?,phase=?,done=total,updated_at=? WHERE id=?',(state,'本地结果已保存，部分同步待重试'if pending else'提取与索引完成',now(),job))
  self.store.execute('UPDATE documents SET status=? WHERE id=?',(state,doc))
