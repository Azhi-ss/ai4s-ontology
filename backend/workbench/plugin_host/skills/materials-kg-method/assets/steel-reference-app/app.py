from pathlib import Path
import os,json,hashlib,zipfile,io,secrets,sqlite3
from flask import Flask,request,jsonify,render_template,session,send_file,abort
from werkzeug.exceptions import HTTPException
from steelkg.config import ROOT,Settings,SECRET_KEYS
from steelkg.store import Store,uid,now,encode,decode
from steelkg.schema import Ontology
from steelkg.pipeline import Pipeline,Services
from steelkg.provider import DeepSeek,EXTRACTION_SYSTEM,VISION_SYSTEM
from steelkg.parsing import SUPPORTED
from steelkg.integrations import Neo4jGraph
from steelkg.retrieval import retrieve

def create_app(runtime_root=None,provider_factory=DeepSeek,testing=False):
 settings=Settings(runtime_root);store=Store(settings.root/'steelkg.sqlite3');schema=Ontology();services=Services(store,settings)
 app=Flask(__name__);app.config.update(TESTING=testing,MAX_CONTENT_LENGTH=60*1024*1024,SECRET_KEY=(settings.root/'session.key').read_text(),JSON_AS_ASCII=False)
 app.json.ensure_ascii=False
 pipe=Pipeline(store,settings,schema,services,provider_factory)
 app.extensions.update(store=store,settings=settings,ontology=schema,pipeline=pipe,services=services)
 if not store.one('SELECT id FROM knowledge_bases LIMIT 1'):store.execute('INSERT INTO knowledge_bases VALUES(?,?,?)',('steel-default','钢铁工艺知识库',now()))
 @app.before_request
 def protect_local():
  if request.host.split(':')[0]not in ['127.0.0.1','localhost','[']:abort(400,'仅允许本机主机名')
  session.setdefault('csrf',secrets.token_hex(24))
  if not testing and request.method in ['POST','PATCH','DELETE']and request.headers.get('X-CSRF-Token')!=session['csrf']:abort(403,'请求校验失效，请刷新页面后重试')
 @app.after_request
 def headers(response):
  response.headers['X-Content-Type-Options']='nosniff';response.headers['X-Frame-Options']='DENY'
  response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'"
  response.headers['Cache-Control']='no-store';return response
 @app.errorhandler(Exception)
 def error(exc):
  if isinstance(exc,HTTPException):return jsonify(error=exc.description),exc.code
  if isinstance(exc,ValueError):return jsonify(error=str(exc)),400
  if testing:raise exc
  # Avoid returning credentials or request bodies in arbitrary exception messages.
  return jsonify(error='操作未完成：'+type(exc).__name__+'，请检查服务配置或任务错误'),500
 @app.context_processor
 def context():return {'csrf_token':session.get('csrf','')}
 @app.get('/')
 def home():return render_template('index.html',page='workbench')
 @app.get('/settings')
 def settings_page():return render_template('settings.html',page='settings')
 @app.get('/documents/<doc>')
 def document_page(doc):
  kb=request.args.get('kb','steel-default');document=store.document(kb,doc)
  return render_template('document.html',page='document',document=document,kb=kb)
 @app.get('/api/knowledge-bases')
 def knowledge_bases():return jsonify(store.rows('SELECT * FROM knowledge_bases ORDER BY created_at'))
 @app.post('/api/knowledge-bases')
 def add_kb():
  name=str((request.get_json()or{}).get('name','')).strip()
  if not 1<=len(name)<=100:raise ValueError('知识库名称应为1—100字符')
  kid=uid('kb_');store.execute('INSERT INTO knowledge_bases VALUES(?,?,?)',(kid,name,now()));return jsonify(id=kid,name=name),201
 @app.get('/api/stats')
 def stats():return jsonify(store.stats(request.args.get('kb','steel-default')))
 @app.get('/api/settings')
 def get_settings():return jsonify(settings.public())
 @app.post('/api/settings')
 def save_settings():
  before=settings.get();result=settings.save(request.get_json()or{});after=settings.get()
  for target,keys in [('zvec',['embedding_model','embedding_local_path','embedding_device']),('neo4j',['neo4j_uri','neo4j_user','neo4j_password','neo4j_database'])]:
   if any(before[k]!=after[k]for k in keys):store.execute("UPDATE sync_tasks SET state='pending',error='服务配置已改变，请重试同步',updated_at=? WHERE target=?",(now(),target))
  return jsonify(result)
 @app.get('/api/schema')
 def get_schema():return jsonify(schema.compact())
 @app.get('/api/prompts')
 def prompts():return jsonify(extraction=EXTRACTION_SYSTEM,vision=VISION_SYSTEM,ontology_sha256=schema.sha256)
 @app.get('/api/health')
 def health():
  cfg=settings.get()
  return jsonify(deepseek_configured=bool(cfg['deepseek_api_key']),neo4j_configured=bool(cfg['neo4j_password']),embedding_model=cfg['embedding_model'],ontology_version=schema.raw['schema_version'],ontology_counts=schema.raw['counts'],ontology_sha256=schema.sha256)
 @app.post('/api/services/test')
 def test_service():
  kind=(request.get_json()or{}).get('service');cfg=settings.get()
  try:
   if kind=='deepseek':
    result=provider_factory(cfg).models();return jsonify(ready=True,models=result.get('data',[]))
   if kind=='neo4j':return jsonify(Neo4jGraph(cfg,store).health())
   if kind=='embedding':
    emb=services.vector(cfg).embedding;vec=emb.embed(['钢铁工艺参数与质量验收'])[0]
    return jsonify(ready=True,model=cfg['embedding_model'],dimension=len(vec),fingerprint=emb.fingerprint)
   raise ValueError('未知服务')
  except Exception as exc:return jsonify(ready=False,error=pipe.safe_error(exc,cfg)),400
 @app.get('/api/documents')
 def documents():
  kb=request.args.get('kb','steel-default');store.kb(kb)
  return jsonify(store.rows('SELECT id,kb_id,filename,sha256,status,created_at FROM documents WHERE kb_id=? ORDER BY created_at DESC',(kb,)))
 @app.post('/api/documents')
 def upload():
  kb=request.form.get('kb','steel-default');store.kb(kb);file=request.files.get('file')
  if not file or not file.filename:raise ValueError('请选择文件')
  filename=Path(file.filename).name;ext=Path(filename).suffix.lower()
  if ext not in SUPPORTED:raise ValueError('不支持该格式；Word请使用.docx，表格请使用.xlsx或.csv')
  folder=settings.root/'originals';folder.mkdir(exist_ok=True);doc=uid('doc_');path=folder/(doc+ext);file.save(path)
  if not path.stat().st_size:path.unlink();raise ValueError('文件为空')
  sha=hashlib.sha256(path.read_bytes()).hexdigest();existing=store.one('SELECT id FROM documents WHERE kb_id=? AND sha256=?',(kb,sha))
  if existing:path.unlink();return jsonify(id=existing['id'],deduplicated=True)
  if ext in ['.docx','.xlsx']:
   try:
    with zipfile.ZipFile(path)as z:
     infos=z.infolist()
     if len(infos)>6000 or sum(r.file_size for r in infos)>250*1024*1024:raise ValueError('Office文档展开后过大，请拆分')
   except zipfile.BadZipFile:path.unlink();raise ValueError('Office文件损坏或格式不符')from None
  try:store.execute('INSERT INTO documents VALUES(?,?,?,?,?,?,?)',(doc,kb,filename,sha,str(path),'uploaded',now()))
  except sqlite3.IntegrityError:
   path.unlink();existing=store.one('SELECT id FROM documents WHERE kb_id=? AND sha256=?',(kb,sha))
   if existing:return jsonify(id=existing['id'],deduplicated=True)
   raise
  return jsonify(id=doc,deduplicated=False),201
 @app.post('/api/documents/<doc>/jobs')
 def start_job(doc):
  data=request.get_json()or{};job=pipe.start(data.get('kb','steel-default'),doc,data.get('mode','full'));return jsonify(job_id=job),202
 @app.post('/api/jobs/<job>/cancel')
 def cancel_job(job):
  kb=(request.get_json()or{}).get('kb','steel-default');row=store.one('SELECT * FROM jobs WHERE id=? AND kb_id=?',(job,kb))
  if not row:raise ValueError('任务不存在')
  if row['state']not in ['queued','running']:raise ValueError('该任务当前不能停止')
  store.execute("UPDATE jobs SET state='cancelling' WHERE id=?",(job,));return jsonify(state='cancelling')
 @app.get('/api/documents/<doc>/detail')
 def detail(doc):
  kb=request.args.get('kb','steel-default');document=store.document(kb,doc);document.pop('path',None)
  chunks=store.rows('SELECT * FROM chunks WHERE kb_id=? AND document_id=? ORDER BY ordinal LIMIT 100',(kb,doc))
  assets=store.rows('SELECT id,ordinal,kind,locator,status,error,confidence,text FROM assets WHERE document_id=? AND kb_id=? ORDER BY ordinal LIMIT 100',(doc,kb))
  entities=store.rows('SELECT DISTINCT e.* FROM entities e JOIN mentions m ON m.entity_id=e.id WHERE m.document_id=? AND e.kb_id=? LIMIT 200',(doc,kb))
  relations=store.rows('SELECT DISTINCT r.*,a.name source_name,b.name target_name FROM relations r JOIN relation_evidence v ON v.relation_id=r.id JOIN entities a ON a.id=r.source_id JOIN entities b ON b.id=r.target_id WHERE v.document_id=? AND r.kb_id=? LIMIT 200',(doc,kb))
  metrics=store.rows('SELECT f.*,e.name subject_name FROM numeric_facts f JOIN entities e ON e.id=f.entity_id WHERE f.document_id=? AND f.kb_id=? LIMIT 200',(doc,kb))
  reviews=store.rows('SELECT * FROM reviews WHERE document_id=? AND kb_id=? ORDER BY created_at DESC LIMIT 100',(doc,kb))
  attributes=store.rows('SELECT a.* FROM attributes a JOIN chunks c ON c.id=a.chunk_id WHERE c.document_id=? AND a.kb_id=? LIMIT 400',(doc,kb))
  mentions=store.rows('SELECT * FROM mentions WHERE document_id=? AND kb_id=? LIMIT 400',(doc,kb))
  relation_evidence=store.rows('SELECT * FROM relation_evidence WHERE document_id=? AND kb_id=? LIMIT 400',(doc,kb))
  jobs=store.rows('SELECT * FROM jobs WHERE document_id=? AND kb_id=? ORDER BY created_at DESC LIMIT 8',(doc,kb))
  sync=store.rows('SELECT * FROM sync_tasks WHERE document_id=? AND kb_id=?',(doc,kb))
  totals={}
  for table in ['chunks','assets','numeric_facts','reviews']:totals[table]=store.one(f'SELECT COUNT(*) n FROM {table} WHERE document_id=? AND kb_id=?',(doc,kb))['n']
  totals['entities']=store.one('SELECT COUNT(DISTINCT entity_id)n FROM mentions WHERE document_id=? AND kb_id=?',(doc,kb))['n'];totals['relations']=store.one('SELECT COUNT(DISTINCT relation_id)n FROM relation_evidence WHERE document_id=? AND kb_id=?',(doc,kb))['n']
  for r in chunks:r['segments']=decode(r['segments'],[])
  for r in assets:r['locator']=decode(r['locator'],{})
  return jsonify(document=document,chunks=chunks,assets=assets,entities=entities,attributes=attributes,mentions=mentions,relation_evidence=relation_evidence,relations=relations,numeric_facts=metrics,reviews=reviews,jobs=jobs,sync=sync,totals=totals,preview_limits={'chunks':100,'assets':100,'entities':200,'relations':200,'metrics':200,'reviews':100})
 @app.get('/api/chunks/<chunk>')
 def chunk_detail(chunk):
  kb=request.args.get('kb','steel-default');row=store.one('SELECT * FROM chunks WHERE id=? AND kb_id=?',(chunk,kb))
  if not row:raise ValueError('切片不存在或不属于当前知识库')
  row['segments']=decode(row['segments'],[]);return jsonify(row)
 @app.get('/api/assets/<asset>/image')
 def image(asset):
  kb=request.args.get('kb','steel-default');row=store.one('SELECT * FROM assets WHERE id=? AND kb_id=?',(asset,kb))
  if not row or not row['path']:abort(404)
  path=Path(row['path']).resolve()
  if not path.is_relative_to(settings.root):abort(403)
  return send_file(path,mimetype='image/png')
 @app.get('/api/documents/<doc>/original')
 def original(doc):
  row=store.document(request.args.get('kb','steel-default'),doc);return send_file(row['path'],as_attachment=True,download_name=row['filename'])
 @app.get('/api/documents/<doc>/export')
 def export(doc):
  kb=request.args.get('kb','steel-default');document=store.document(kb,doc);document.pop('path',None)
  tables={}
  for table in ['assets','chunks','mentions','relation_evidence','numeric_facts','reviews','checkpoints','sync_tasks','vector_passages','runs']:
   tables[table]=store.rows(f'SELECT * FROM {table} WHERE document_id=? AND kb_id=?',(doc,kb))
  for asset in tables['assets']:asset.pop('path',None)
  tables['entities']=store.rows('SELECT DISTINCT e.* FROM entities e JOIN mentions m ON m.entity_id=e.id WHERE m.document_id=? AND e.kb_id=?',(doc,kb))
  tables['relations']=store.rows('SELECT DISTINCT r.* FROM relations r JOIN relation_evidence v ON v.relation_id=r.id WHERE v.document_id=? AND r.kb_id=?',(doc,kb))
  tables['attributes']=store.rows('SELECT a.* FROM attributes a JOIN chunks c ON c.id=a.chunk_id WHERE c.document_id=? AND a.kb_id=?',(doc,kb))
  raw=encode(dict(document=document,ontology_sha256=schema.sha256,tables=tables)).encode()
  return send_file(io.BytesIO(raw),mimetype='application/json',as_attachment=True,download_name=doc+'_extraction.json')
 @app.get('/api/retrieval')
 def retrieval():return jsonify(retrieve(store,services,settings.get(),request.args.get('kb','steel-default'),request.args.get('q',''),int(request.args.get('depth',2))))
 @app.get('/api/numeric-facts')
 def numeric_facts():
  kb=request.args.get('kb','steel-default');store.kb(kb);sql='SELECT * FROM numeric_facts WHERE kb_id=?';args=[kb]
  for field in ['entity_id','metric_code','document_id']:
   if request.args.get(field):sql+=' AND '+field+'=?';args.append(request.args[field])
  if request.args.get('value_min'):
   from steelkg.validation import decimal_text
   minimum=decimal_text(request.args['value_min']);sql+=' AND decimal_cmp(decimal_value,?)>=0';args.append(minimum)
  return jsonify(store.rows(sql+' LIMIT 200',args))
 return app

if __name__=='__main__':
 from waitress import serve
 app=create_app();port=int(os.environ.get('PORT','5058'));print(f'钢铁知识提取工作台：http://127.0.0.1:{port}',flush=True)
 serve(app,host='127.0.0.1',port=port,threads=6)
