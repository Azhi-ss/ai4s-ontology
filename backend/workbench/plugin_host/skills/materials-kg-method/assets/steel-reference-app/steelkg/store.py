import sqlite3,json,uuid,hashlib
from decimal import Decimal,InvalidOperation
from datetime import datetime,timezone
from contextlib import contextmanager

def now():return datetime.now(timezone.utc).isoformat()
def uid(prefix=''):return prefix+uuid.uuid4().hex
def stable(*parts):return hashlib.sha256('\0'.join(map(str,parts)).encode()).hexdigest()[:32]
def encode(value):return json.dumps(value,ensure_ascii=False,default=str)
def decode(value,default=None):return json.loads(value)if value else default

DDL='''
CREATE TABLE IF NOT EXISTS knowledge_bases(id TEXT PRIMARY KEY,name TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS documents(id TEXT PRIMARY KEY,kb_id TEXT NOT NULL REFERENCES knowledge_bases(id),filename TEXT NOT NULL,sha256 TEXT NOT NULL,path TEXT NOT NULL,status TEXT NOT NULL,created_at TEXT NOT NULL,UNIQUE(kb_id,sha256));
CREATE TABLE IF NOT EXISTS assets(id TEXT PRIMARY KEY,kb_id TEXT NOT NULL,document_id TEXT NOT NULL REFERENCES documents(id),ordinal INTEGER NOT NULL,kind TEXT NOT NULL,path TEXT,locator TEXT NOT NULL,native_text TEXT,structured TEXT,text TEXT,status TEXT NOT NULL,error TEXT,confidence REAL);
CREATE TABLE IF NOT EXISTS chunks(id TEXT PRIMARY KEY,kb_id TEXT NOT NULL,document_id TEXT NOT NULL REFERENCES documents(id),ordinal INTEGER NOT NULL,chapter TEXT NOT NULL,text TEXT NOT NULL,segments TEXT NOT NULL,sha256 TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'pending',UNIQUE(document_id,ordinal));
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,kb_id TEXT NOT NULL,document_id TEXT NOT NULL REFERENCES documents(id),state TEXT NOT NULL,phase TEXT NOT NULL,done INTEGER NOT NULL DEFAULT 0,total INTEGER NOT NULL DEFAULT 0,error TEXT,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,config TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,kb_id TEXT NOT NULL,document_id TEXT NOT NULL,chunk_id TEXT,job_id TEXT NOT NULL,pass_name TEXT NOT NULL,model TEXT NOT NULL,request_hash TEXT NOT NULL,raw_response TEXT,usage TEXT,error TEXT,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS entities(id TEXT PRIMARY KEY,kb_id TEXT NOT NULL,type TEXT NOT NULL,name TEXT NOT NULL,description TEXT NOT NULL,aliases TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS mentions(id TEXT PRIMARY KEY,kb_id TEXT NOT NULL,entity_id TEXT NOT NULL REFERENCES entities(id),document_id TEXT NOT NULL,chunk_id TEXT NOT NULL REFERENCES chunks(id),quote TEXT NOT NULL,start INTEGER NOT NULL,end INTEGER NOT NULL,confidence REAL NOT NULL,run_id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS attributes(id TEXT PRIMARY KEY,kb_id TEXT NOT NULL,entity_id TEXT NOT NULL REFERENCES entities(id),property TEXT NOT NULL,value_json TEXT NOT NULL,chunk_id TEXT NOT NULL REFERENCES chunks(id),quote TEXT NOT NULL,confidence REAL NOT NULL);
CREATE TABLE IF NOT EXISTS relations(id TEXT PRIMARY KEY,kb_id TEXT NOT NULL,source_id TEXT NOT NULL REFERENCES entities(id),target_id TEXT NOT NULL REFERENCES entities(id),type TEXT NOT NULL,qualifiers TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS relation_evidence(id TEXT PRIMARY KEY,kb_id TEXT NOT NULL,relation_id TEXT NOT NULL REFERENCES relations(id),chunk_id TEXT NOT NULL REFERENCES chunks(id),document_id TEXT NOT NULL,quote TEXT NOT NULL,confidence REAL NOT NULL,run_id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS numeric_facts(id TEXT PRIMARY KEY,kb_id TEXT NOT NULL,entity_id TEXT NOT NULL REFERENCES entities(id),document_id TEXT NOT NULL,chunk_id TEXT NOT NULL REFERENCES chunks(id),metric_code TEXT NOT NULL,metric_label TEXT NOT NULL,value_text TEXT NOT NULL,decimal_value TEXT,lower_value TEXT,upper_value TEXT,comparator TEXT NOT NULL,unit TEXT NOT NULL,basis TEXT NOT NULL,conditions TEXT NOT NULL,quote TEXT NOT NULL,confidence REAL NOT NULL,run_id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reviews(id TEXT PRIMARY KEY,kb_id TEXT NOT NULL,document_id TEXT NOT NULL,chunk_id TEXT,kind TEXT NOT NULL,reason TEXT NOT NULL,candidate TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS checkpoints(id TEXT PRIMARY KEY,kb_id TEXT NOT NULL,document_id TEXT NOT NULL,chunk_id TEXT NOT NULL,summary TEXT NOT NULL,entity_ids TEXT NOT NULL,unresolved TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sync_tasks(id TEXT PRIMARY KEY,kb_id TEXT NOT NULL,document_id TEXT NOT NULL,target TEXT NOT NULL,state TEXT NOT NULL,error TEXT,updated_at TEXT NOT NULL,UNIQUE(document_id,target));
CREATE TABLE IF NOT EXISTS vector_passages(id TEXT PRIMARY KEY,kb_id TEXT NOT NULL,document_id TEXT NOT NULL,chunk_id TEXT NOT NULL,start INTEGER NOT NULL,end INTEGER NOT NULL,text TEXT NOT NULL,fingerprint TEXT NOT NULL,UNIQUE(chunk_id,start,fingerprint));
CREATE INDEX IF NOT EXISTS idx_chunk_scope ON chunks(kb_id,document_id,ordinal);
CREATE INDEX IF NOT EXISTS idx_entity_scope ON entities(kb_id,name,type);
CREATE INDEX IF NOT EXISTS idx_numeric_scope ON numeric_facts(kb_id,entity_id,metric_code);
CREATE INDEX IF NOT EXISTS idx_mention_scope ON mentions(kb_id,chunk_id);
CREATE INDEX IF NOT EXISTS idx_relation_scope ON relations(kb_id,source_id,target_id);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(id UNINDEXED,kb_id UNINDEXED,text,tokenize='trigram');
'''

class Store:
 def __init__(self,path):
  self.path=str(path)
  with self.connect()as c:c.executescript(DDL)
  with self.connect()as c:
   c.execute("UPDATE jobs SET state='interrupted',error='服务重启，任务可重试',updated_at=? WHERE state IN ('queued','running')",(now(),))
 def connect(self):
  c=sqlite3.connect(self.path,timeout=30);c.row_factory=sqlite3.Row
  c.execute('PRAGMA foreign_keys=ON');c.execute('PRAGMA journal_mode=WAL');c.execute('PRAGMA busy_timeout=30000')
  def decmp(a,b):
   try:return int(Decimal(a)>Decimal(b))-int(Decimal(a)<Decimal(b))
   except (InvalidOperation,TypeError):return None
  c.create_function('decimal_cmp',2,decmp)
  return c
 @contextmanager
 def transaction(self):
  c=self.connect()
  try:
   c.execute('BEGIN IMMEDIATE');yield c;c.commit()
  except Exception:c.rollback();raise
  finally:c.close()
 def rows(self,sql,args=()):
  with self.connect()as c:return [dict(r)for r in c.execute(sql,args).fetchall()]
 def one(self,sql,args=()):
  rows=self.rows(sql,args);return rows[0]if rows else None
 def execute(self,sql,args=()):
  with self.transaction()as c:c.execute(sql,args)
 def kb(self,kb):
  row=self.one('SELECT * FROM knowledge_bases WHERE id=?',(kb,))
  if not row:raise ValueError('知识库不存在')
  return row
 def document(self,kb,doc):
  row=self.one('SELECT * FROM documents WHERE id=? AND kb_id=?',(doc,kb))
  if not row:raise ValueError('文档不存在或不属于当前知识库')
  return row
 def progress(self,job,phase,done=0,total=0):self.execute("UPDATE jobs SET phase=?,state=CASE WHEN state='cancelling' THEN state ELSE 'running' END,done=?,total=?,updated_at=? WHERE id=?",(phase,done,total,now(),job))
 def sync_state(self,kb,doc,target,state,error=None):
  self.execute('INSERT INTO sync_tasks VALUES(?,?,?,?,?,?,?) ON CONFLICT(document_id,target) DO UPDATE SET state=excluded.state,error=excluded.error,updated_at=excluded.updated_at',(stable(doc,target),kb,doc,target,state,error,now()))
 def stats(self,kb):
  self.kb(kb);out={}
  for table in ['documents','chunks','entities','relations','numeric_facts','reviews','vector_passages']:out[table]=self.one(f'SELECT COUNT(*) n FROM {table} WHERE kb_id=?',(kb,))['n']
  return out
