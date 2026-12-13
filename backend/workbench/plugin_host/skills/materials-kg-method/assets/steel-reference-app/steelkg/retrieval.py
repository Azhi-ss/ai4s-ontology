import re,json
from .store import decode
from .integrations import Neo4jGraph

def terms(query):
 out=re.findall(r'[A-Za-z][A-Za-z0-9_.+/-]*',query)
 for word in re.findall(r'[\u4e00-\u9fff]+',query):
  for stop in ['请问','什么','是多少','有哪些','如何','这个','我们','的']:word=word.replace(stop,' ')
  for part in word.split():
   if 2<=len(part)<=8:out.append(part)
   if len(part)>2:out.extend(part[i:i+2]for i in range(len(part)-1))
 return list(dict.fromkeys(t for t in out if len(t)>=2))[:24]

def retrieve(store,services,cfg,kb,query,depth=2):
 store.kb(kb)
 if not 1<=len(query)<=1500:raise ValueError('检索问题长度应为1—1500字符')
 keywords=terms(query);lexical={};warnings=[]
 for word in keywords[:16]:
  for row in store.rows('SELECT id,text FROM chunks WHERE kb_id=? AND text LIKE ? ESCAPE "\\" ORDER BY ordinal LIMIT 20',(kb,'%'+word.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%')):
   lexical[row['id']]=lexical.get(row['id'],0)+1
 ranked={cid:score for cid,score in sorted(lexical.items(),key=lambda x:x[1],reverse=True)[:30]}
 vector_status='not_indexed'
 if store.one('SELECT id FROM vector_passages WHERE kb_id=? LIMIT 1',(kb,)):
  try:
   for i,hit in enumerate(services.vector(cfg).search(kb,query,12)):ranked[hit['chunk_id']]=ranked.get(hit['chunk_id'],0)+5/(1+i)
   vector_status='ready'
  except Exception:vector_status='unavailable';warnings.append('向量检索不可用，已保留关键词检索结果')
 seed_ids=[]
 for word in keywords[:12]:
  seed_ids += [r['id']for r in store.rows('SELECT id FROM entities WHERE kb_id=? AND (name LIKE ? OR aliases LIKE ?) LIMIT 8',(kb,'%'+word+'%','%'+word+'%'))]
 for cid in list(ranked)[:8]:seed_ids += [r['entity_id']for r in store.rows('SELECT DISTINCT entity_id FROM mentions WHERE kb_id=? AND chunk_id=? LIMIT 8',(kb,cid))]
 seed_ids=list(dict.fromkeys(seed_ids))[:12]
 graph={'nodes':[],'relations':[]};graph_status='unavailable'
 try:
  if not seed_ids:graph_status='no_seeds';warnings.append('尚无已抽取实体种子，本次未执行图多跳')
  else:graph=Neo4jGraph(cfg,store).expand(kb,seed_ids,depth,100);graph_status='ready'
 except Exception:warnings.append('Neo4j未连接，本次没有图多跳结果')
 entity_ids=list(dict.fromkeys(seed_ids+[n['id']for n in graph['nodes']]))[:100]
 for eid in entity_ids:
  for r in store.rows('SELECT DISTINCT chunk_id FROM mentions WHERE kb_id=? AND entity_id=? LIMIT 5',(kb,eid)):ranked[r['chunk_id']]=ranked.get(r['chunk_id'],0)+1
 chunks=[]
 for cid,_ in sorted(ranked.items(),key=lambda x:x[1],reverse=True)[:12]:
  row=store.one('SELECT c.*,d.filename FROM chunks c JOIN documents d ON d.id=c.document_id WHERE c.id=? AND c.kb_id=?',(cid,kb))
  if row:row['segments']=decode(row['segments'],[]);chunks.append(row)
 metrics=[];attributes=[]
 for eid in entity_ids:
  metrics.extend(store.rows('SELECT * FROM numeric_facts WHERE kb_id=? AND entity_id=? LIMIT 12',(kb,eid)))
  attributes.extend(store.rows('SELECT * FROM attributes WHERE kb_id=? AND entity_id=? LIMIT 12',(kb,eid)))
 if not metrics:
  for chunk in chunks[:6]:metrics.extend(store.rows('SELECT * FROM numeric_facts WHERE kb_id=? AND chunk_id=? LIMIT 12',(kb,chunk['id'])))
 metrics=list({m['id']:m for m in metrics}.values())[:60]
 for metric in metrics:metric['conditions']=decode(metric['conditions'],{})
 for attr in attributes:attr['value']=decode(attr.pop('value_json'))
 pending=store.one("SELECT COUNT(*) n FROM sync_tasks WHERE kb_id=? AND state<>'done'",(kb,))['n']
 if pending:warnings.append('存在尚未同步的文档，图谱或向量检索范围可能不完整')
 packet=dict(knowledge_base_id=kb,query=query,keywords=keywords,graph=graph,chunks=chunks,numeric_facts=metrics,attributes=attributes[:80],graph_status=graph_status,vector_status=vector_status,warnings=warnings,answer_generated=False)
 # A bounded, reviewable context packet for a later answering module.
 while len(json.dumps(packet,ensure_ascii=False))>50000:
  if len(packet['chunks'])>3:packet['chunks'].pop()
  elif len(packet['numeric_facts'])>5:packet['numeric_facts'].pop()
  elif packet['attributes']:packet['attributes'].pop()
  else:break
 return packet
