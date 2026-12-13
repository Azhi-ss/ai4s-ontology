import json,re,threading,hashlib,inspect
from pathlib import Path
from .store import decode,encode,stable

class IntegrationError(RuntimeError):pass

class Neo4jGraph:
 def __init__(self,config,store):self.cfg=config;self.store=store
 def driver(self):
  from neo4j import GraphDatabase
  if not self.cfg.get('neo4j_password'):raise IntegrationError('Neo4j密码尚未配置')
  return GraphDatabase.driver(self.cfg['neo4j_uri'],auth=(self.cfg['neo4j_user'],self.cfg['neo4j_password']),connection_timeout=5,max_transaction_retry_time=8)
 def health(self):
  with self.driver()as driver:driver.verify_connectivity()
  return {'ready':True,'database':self.cfg['neo4j_database']}
 def sync(self,kb,doc):
  self.store.document(kb,doc)
  entities=self.store.rows('SELECT DISTINCT e.* FROM entities e JOIN mentions m ON e.id=m.entity_id WHERE m.document_id=? AND e.kb_id=?',(doc,kb))
  relations=self.store.rows('SELECT DISTINCT r.* FROM relations r JOIN relation_evidence v ON r.id=v.relation_id WHERE v.document_id=? AND r.kb_id=?',(doc,kb))
  ids={e['id']for e in entities}|{r[k]for r in relations for k in ['source_id','target_id']}
  for eid in ids-{e['id']for e in entities}:
   row=self.store.one('SELECT * FROM entities WHERE id=? AND kb_id=?',(eid,kb))
   if row:entities.append(row)
  chunks=self.store.rows('SELECT id,ordinal,chapter,sha256 FROM chunks WHERE document_id=? AND kb_id=?',(doc,kb))
  facts=self.store.rows('SELECT id,entity_id,chunk_id,metric_code,metric_label FROM numeric_facts WHERE document_id=? AND kb_id=?',(doc,kb))
  mentions=self.store.rows('SELECT * FROM mentions WHERE document_id=? AND kb_id=?',(doc,kb))
  document=self.store.document(kb,doc)
  with self.driver()as driver:
   with driver.session(database=self.cfg['neo4j_database'])as session:
    for label in ['SteelKGEntity','SteelKGChunk','SteelKGDocument','SteelKGNumericFact','SteelKGEvidence']:
     session.run(f'CREATE CONSTRAINT {label.lower()}_id IF NOT EXISTS FOR (n:{label}) REQUIRE n.id IS UNIQUE').consume()
    def write(tx):
     tx.run('MERGE (d:SteelKGDocument {id:$doc}) SET d.kb_id=$kb,d.name=$name,d.sha256=$sha',doc=doc,kb=kb,name=document['filename'],sha=document['sha256']).consume()
     tx.run('UNWIND $rows AS r MERGE(c:SteelKGChunk {id:r.id}) SET c.kb_id=$kb,c.document_id=$doc,c.ordinal=r.ordinal,c.chapter=r.chapter,c.sha256=r.sha256 WITH c MATCH(d:SteelKGDocument {id:$doc}) MERGE(d)-[:HAS_CHUNK]->(c)',rows=chunks,kb=kb,doc=doc).consume()
     tx.run('UNWIND $rows AS r MERGE(e:SteelKGEntity {id:r.id}) SET e.kb_id=$kb,e.type=r.type,e.name=r.name,e.description=r.description,e.aliases_json=r.aliases',rows=entities,kb=kb).consume()
     for m in mentions:
      tx.run('MATCH(e:SteelKGEntity {id:$entity,kb_id:$kb}) MATCH(c:SteelKGChunk {id:$chunk,kb_id:$kb}) MERGE(v:SteelKGEvidence {id:$id}) SET v.kb_id=$kb,v.quote=$quote,v.confidence=$confidence,v.document_id=$doc MERGE(e)-[:SUPPORTED_BY]->(v) MERGE(v)-[:IN_CHUNK]->(c)',entity=m['entity_id'],chunk=m['chunk_id'],id=m['id'],kb=kb,quote=m['quote'],confidence=m['confidence'],doc=doc).consume()
     for r in relations:
      if not re.fullmatch('[A-Za-z_][A-Za-z0-9_]*',r['type']):raise IntegrationError('非法关系标签')
      ev=self.store.rows('SELECT id,quote,chunk_id,document_id FROM relation_evidence WHERE relation_id=? AND kb_id=?',(r['id'],kb))
      tx.run(f'MATCH(a:SteelKGEntity {{id:$source,kb_id:$kb}}) MATCH(b:SteelKGEntity {{id:$target,kb_id:$kb}}) MERGE(a)-[r:`{r["type"]}` {{id:$id}}]->(b) SET r.kb_id=$kb,r.kind="domain",r.qualifiers_json=$qualifiers,r.evidence_json=$evidence',source=r['source_id'],target=r['target_id'],kb=kb,id=r['id'],qualifiers=r['qualifiers'],evidence=encode(ev)).consume()
     tx.run('UNWIND $rows AS r MATCH(e:SteelKGEntity {id:r.entity_id,kb_id:$kb}) MERGE(f:SteelKGNumericFact {id:r.id}) SET f.kb_id=$kb,f.chunk_id=r.chunk_id,f.metric_code=r.metric_code,f.metric_label=r.metric_label,f.sql_table="numeric_facts" MERGE(e)-[:HAS_NUMERIC_FACT]->(f)',rows=facts,kb=kb).consume()
    session.execute_write(write)
  return {'entities':len(entities),'relations':len(relations),'numeric_links':len(facts),'chunks':len(chunks)}
 def expand(self,kb,seeds,depth=2,limit=120):
  depth=max(1,min(int(depth),3));frontier=list(dict.fromkeys(seeds))[:12];nodes={};edges={}
  if not frontier:return {'nodes':[],'relations':[]}
  with self.driver()as driver:
   with driver.session(database=self.cfg['neo4j_database'])as session:
    for _ in range(depth):
     if not frontier or len(edges)>=limit:break
     from neo4j import Query
     result=session.run(Query('MATCH(a:SteelKGEntity)-[r]-(b:SteelKGEntity) WHERE a.id IN $ids AND a.kb_id=$kb AND b.kb_id=$kb AND r.kb_id=$kb AND r.kind="domain" RETURN a.id AS a,a.name AS an,a.type AS at,b.id AS b,b.name AS bn,b.type AS bt,startNode(r).id AS source,endNode(r).id AS target,r.id AS id,type(r) AS type,r.qualifiers_json AS qualifiers LIMIT $limit',timeout=8),ids=frontier,kb=kb,limit=limit-len(edges))
     next_ids=[]
     for row in result:
      for prefix in ['a','b']:
       eid=row[prefix]
       if eid not in nodes:next_ids.append(eid)
       nodes[eid]=dict(id=eid,name=row[prefix+'n'],type=row[prefix+'t'])
      edges[row['id']]=dict(id=row['id'],source=row['source'],target=row['target'],type=row['type'],qualifiers=decode(row['qualifiers'],{}))
     frontier=list(dict.fromkeys(next_ids))
  return {'nodes':list(nodes.values()),'relations':list(edges.values())}

class Embeddings:
 def __init__(self,cfg,root):self.cfg=cfg;self.root=Path(root);self.model=None;self.lock=threading.RLock();self.fingerprint=None
 def load(self):
  with self.lock:
   if self.model is None:
    from sentence_transformers import SentenceTransformer
    path=self.cfg.get('embedding_local_path')or self.cfg['embedding_model']
    self.model=SentenceTransformer(path,cache_folder=str(self.root/'models'),device=self.cfg['embedding_device'],trust_remote_code=False)
    dim=self.model.get_sentence_embedding_dimension()
    try:revision=self.model[0].auto_model.config._commit_hash
    except AttributeError:revision='local'
    self.fingerprint=stable(path,revision,dim,'normalized-fp32')
   return self.model
 def passages(self,text,window=300):
  model=self.load();out=[];pos=0;limit=int(model.max_seq_length)-4
  while pos<len(text):
   end=min(len(text),pos+window)
   while end>pos+1 and len(model.tokenizer.encode(text[pos:end],add_special_tokens=True,truncation=False))>limit:end=pos+(end-pos)//2
   if end<=pos:raise IntegrationError('嵌入分片无法满足模型长度限制')
   out.append((pos,end,text[pos:end]))
   if end==len(text):break
   pos=max(pos+1,end-40)
  return out
 def embed(self,texts):
  with self.lock:
   model=self.load()
   for text in texts:
    if len(model.tokenizer.encode(text,add_special_tokens=True,truncation=False))>model.max_seq_length:raise IntegrationError('嵌入输入过长，拒绝静默截断')
   return model.encode(texts,batch_size=16,normalize_embeddings=True,show_progress_bar=False).tolist()

class VectorIndex:
 def __init__(self,store,root,embedding):self.store=store;self.root=Path(root);self.embedding=embedding;self.lock=threading.RLock();self.collections={}
 def collection(self,kb):
  self.store.kb(kb);model=self.embedding.load();fingerprint=self.embedding.fingerprint
  import zvec
  key=(kb,fingerprint)
  if key not in self.collections:
   path=self.root/'zvec'/kb/fingerprint;path.parent.mkdir(parents=True,exist_ok=True)
   index_path=str(path)
   if not index_path.isascii():
    # Zvec 0.3 rejects non-ASCII input paths, but accepts project-relative paths.
    # Do not change process cwd, move project files, or create an external data folder.
    import os
    index_path=os.path.relpath(path,Path.cwd())
    if not index_path.isascii():raise IntegrationError('Zvec路径含不支持的字符；请从项目根目录启动，且知识库/索引目录使用ASCII标识')
   if path.exists():collection=zvec.open(index_path)
   else:
    schema=zvec.CollectionSchema(name='steel_chunks',vectors=zvec.VectorSchema('embedding',zvec.DataType.VECTOR_FP32,model.get_sentence_embedding_dimension(),index_param=zvec.HnswIndexParam(metric_type=zvec.MetricType.COSINE)))
    collection=zvec.create_and_open(index_path,schema)
   self.collections[key]=collection
  return self.collections[key]
 def sync(self,kb,doc):
  import zvec
  chunks=self.store.rows('SELECT * FROM chunks WHERE kb_id=? AND document_id=?',(kb,doc));count=0
  with self.lock:
   collection=self.collection(kb);fingerprint=self.embedding.fingerprint
   for chunk in chunks:
    spans=self.embedding.passages(chunk['text'],int(self.embedding.cfg['embedding_window_chars']))
    vectors=self.embedding.embed([s[2]for s in spans])
    records=[]
    for (start,end,text),vector in zip(spans,vectors):
     vid=stable(kb,chunk['id'],start,end,fingerprint);records.append((vid,kb,doc,chunk['id'],start,end,text,fingerprint))
     status=collection.upsert(zvec.Doc(id=vid,vectors={'embedding':vector}))
     ok=getattr(status,'ok',None)
     if callable(ok)and not ok():raise IntegrationError('Zvec写入失败：'+str(status))
    with self.store.transaction()as c:c.executemany('INSERT OR IGNORE INTO vector_passages VALUES(?,?,?,?,?,?,?,?)',records)
    count+=len(records)
   collection.flush()
  return {'vector_passages':count,'embedding_model':self.embedding.cfg['embedding_model'],'fingerprint':fingerprint}
 def search(self,kb,query,topk=10):
  import zvec
  with self.lock:
   collection=self.collection(kb)
   queryspans=self.embedding.passages(query,300)
   if len(queryspans)>3:raise IntegrationError('检索问题过长，请缩短问题')
   vectors=self.embedding.embed([s[2]for s in queryspans])
   qclass=getattr(zvec,'VectorQuery',None)or zvec.Query
   arg='vectors'if 'vectors'in inspect.signature(collection.query).parameters else'queries'
   hits={}
   for vector in vectors:
    for hit in collection.query(**{arg:qclass(field_name='embedding',vector=vector)},topk=topk):
     if hit.id not in hits or hit.score>hits[hit.id].score:hits[hit.id]=hit
   out=[]
   for hit in sorted(hits.values(),key=lambda h:h.score,reverse=True):
    row=self.store.one('SELECT v.* FROM vector_passages v JOIN chunks c ON c.id=v.chunk_id AND c.kb_id=v.kb_id WHERE v.id=? AND v.kb_id=? AND v.fingerprint=?',(hit.id,kb,self.embedding.fingerprint))
    if row:row['score']=float(hit.score);out.append(row)
   return out[:topk]
