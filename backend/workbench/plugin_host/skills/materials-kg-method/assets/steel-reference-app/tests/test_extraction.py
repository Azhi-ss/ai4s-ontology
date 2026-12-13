import io,json,time,copy,zipfile
from pathlib import Path
import pytest
from docx import Document
from PIL import Image
from app import create_app
from steelkg.store import Store,stable,encode,now
from steelkg.schema import Ontology
from steelkg.validation import Validator
from steelkg.chunking import split_assets
from steelkg.parsing import Parser
from steelkg.config import DEFAULTS

TEXT='试样A属于炉批H01。热轧工序R1以试样A为输入。试样A厚度为0.100000000000000001 mm。'
def payload():
 return {'entities':[{'local_id':'w','name':'试样A','type':'Workpiece','definition':'','quote':'试样A属于炉批H01。','confidence':.95,'attributes':[{'property':'identifier','value':'试样A','quote':'试样A属于炉批H01。','confidence':.95}]},{'local_id':'p','name':'热轧工序R1','type':'ProcessExecution','definition':'','quote':'热轧工序R1以试样A为输入。','confidence':.95}],
 'relations':[{'source':'p','target':'w','type':'hasMaterialInput','quote':'热轧工序R1以试样A为输入。','confidence':.95}],
 'numeric_facts':[{'subject':'w','metric_code':'NominalProductThickness','metric_label':'厚度','value_text':'0.100000000000000001','decimal_value':'0.100000000000000001','comparator':'eq','unit':'mm','quote':'试样A厚度为0.100000000000000001 mm。','confidence':.95}], 'schema_candidates':[]}

@pytest.fixture
def db(tmp_path):
 s=Store(tmp_path/'test.sqlite3')
 for kb in ['kb-a','kb-b']:s.execute('INSERT INTO knowledge_bases VALUES(?,?,?)',(kb,kb,now()))
 s.execute('INSERT INTO documents VALUES(?,?,?,?,?,?,?)',('doc-a','kb-a','test.txt','sha','unused','uploaded',now()))
 s.execute('INSERT INTO chunks VALUES(?,?,?,?,?,?,?,?,?)',('chunk-a','kb-a','doc-a',0,'测试',TEXT,'[]','sha','pending'))
 return s

def test_precise_facts_and_idempotent_commit(db):
 v=Validator(db,Ontology(),.75);chunk=db.one('SELECT * FROM chunks WHERE id="chunk-a"')
 a=v.accept(payload(),chunk,'run-a');v.accept(payload(),chunk,'run-b')
 assert a['counts']['rejected']==0
 assert db.one('SELECT COUNT(*) n FROM entities')['n']==2
 assert db.one('SELECT COUNT(*) n FROM relations')['n']==1
 assert db.one('SELECT COUNT(*) n FROM numeric_facts')['n']==1
 assert db.one('SELECT decimal_value FROM numeric_facts')['decimal_value']=='0.100000000000000001'
 assert db.one('SELECT COUNT(*)n FROM numeric_facts WHERE decimal_cmp(decimal_value,?)>0',('0.100000000000000000',))['n']==1
 assert db.one('SELECT COUNT(*)n FROM numeric_facts WHERE decimal_cmp(decimal_value,?)>=0',('0.100000000000000002',))['n']==0

@pytest.mark.parametrize('mutation,reason',[
 (lambda p:p['entities'][0].update(quote='原文没有这句话'),'连续原文'),
 (lambda p:p['relations'][0].update(type='causesEverything'),'端点类型'),
 (lambda p:p['relations'][0].update(source='w',target='p'),'端点类型'),
 (lambda p:p['numeric_facts'][0].update(decimal_value=.1),'十进制字符串'),
 (lambda p:p['numeric_facts'][0].update(decimal_value='0.2'),'原文明示数字'),
 (lambda p:p['numeric_facts'][0].update(unit='MPa'),'单位未在'),
 (lambda p:p['entities'][0].update(confidence=.1),'置信度'),
])
def test_bad_candidates_are_quarantined(db,mutation,reason):
 p=payload();mutation(p);result=Validator(db,Ontology(),.75).accept(p,db.one('SELECT * FROM chunks'),'r')
 assert result['counts']['rejected']>0
 assert any(reason in r['reason']for r in db.rows('SELECT reason FROM reviews'))

def test_cross_scope_identity_is_rejected(db):
 db.execute('INSERT INTO entities VALUES(?,?,?,?,?,?,?)',('foreign','kb-b','Workpiece','试样A','','[]',now()))
 p=payload();p['entities'][0]['existing_id']='foreign'
 result=Validator(db,Ontology(),.75).accept(p,db.one('SELECT * FROM chunks'),'r',['foreign'])
 assert result['counts']['rejected']>=1
 assert not db.one('SELECT * FROM mentions WHERE entity_id="foreign"')

def test_inherited_endpoint_constraints():
 s=Ontology()
 assert s.relation_allowed('hasMaterialInput','HotRollingExecution','SteelProduct')
 assert not s.relation_allowed('hasMaterialInput','SteelProduct','HotRollingExecution')
 assert s.property_allowed('identifier','SteelProduct')

def test_chunk_offsets_cover_every_source_character():
 text=('钢铁工艺采用分阶段处理。温度为850℃，保温30分钟。\n'*80)
 assets=[{'id':'a','text':text,'locator':{'pdf_page':1}},{'id':'b','text':'第二章 产品要求','locator':{'heading_level':1}},{'id':'c','text':'Q355ND产品按明确标准检验。','locator':{'paragraph':2}}]
 chunks=split_assets(assets,'kb','doc',500,70);covered=set()
 for ch in chunks:
  assert len(ch['text'])<=500
  for seg in ch['segments']:
   original=next(a['text']for a in assets if a['id']==seg['asset_id'])
   assert ch['text'][seg['chunk_start']:seg['chunk_end']]==original[seg['asset_start']:seg['asset_end']]
   if seg['asset_id']=='a':covered.update(range(seg['asset_start'],seg['asset_end']))
 assert covered==set(range(len(text)))
 assert chunks[-1]['chapter']=='第二章 产品要求'

def test_docx_paragraphs_tables_and_images(tmp_path):
 doc=Document();doc.add_heading('第一章 轧制',1);doc.add_paragraph('正文由代码直接读取。')
 t=doc.add_table(rows=2,cols=2);t.cell(0,0).text='温度';t.cell(0,1).text='单位';t.cell(1,0).text='850';t.cell(1,1).text='℃'
 img=tmp_path/'figure.png';Image.new('RGB',(100,90),'white').save(img);doc.add_picture(str(img))
 path=tmp_path/'test.docx';doc.save(path)
 assets=Parser(DEFAULTS,'kb','doc',tmp_path/'assets').parse(path)
 assert any(a['kind']=='native'and'直接读取'in a['text']for a in assets)
 assert any(a['locator']['source']=='docx_table'and a['kind']=='visual'for a in assets)
 assert any(a['locator']['source']=='docx_embedded_image'for a in assets)

def test_pdf_always_renders_visual_regions(tmp_path):
 import fitz
 pdf=fitz.open();page=pdf.new_page();page.insert_text((30,30),'Steel 355 MPa');path=tmp_path/'a.pdf';pdf.save(path);pdf.close()
 assets=Parser(DEFAULTS,'kb','doc',tmp_path/'assets').parse(path)
 assert assets and all(a['kind']=='visual'and a['text']is None for a in assets)
 assert assets[0]['locator']['pdf_page']==1

class FakeProvider:
 def __init__(self,cfg):pass
 def json(self,system,user,images=None,model=None):
  if images:return {'text':TEXT,'tables':[],'warnings':[],'confidence':.98},json.dumps({'text':TEXT}),{}
  if '广覆盖提取'in user:return payload(),json.dumps(payload(),ensure_ascii=False),{}
  return {'entities':[],'relations':[],'numeric_facts':[]},'{}',{}

def wait_job(store,job):
 for _ in range(250):
  row=store.one('SELECT * FROM jobs WHERE id=?',(job,))
  if row['state']not in ['queued','running','cancelling']:return row
  time.sleep(.02)
 raise AssertionError('job timed out')

def test_flask_end_to_end_with_explicit_fake_provider(tmp_path,monkeypatch):
 app=create_app(tmp_path/'runtime',provider_factory=FakeProvider,testing=True);store=app.extensions['store'];services=app.extensions['services']
 class OfflineVector:
  def sync(self,kb,doc):raise RuntimeError('explicit offline integration test')
 monkeypatch.setattr(services,'vector',lambda cfg=None:OfflineVector())
 client=app.test_client();response=client.post('/api/documents',data={'kb':'steel-default','file':(io.BytesIO(TEXT.encode()),'试验.txt')})
 assert response.status_code==201;doc=response.json['id']
 job=client.post(f'/api/documents/{doc}/jobs',json={'kb':'steel-default','mode':'full'}).json['job_id'];result=wait_job(store,job)
 assert result['state']=='completed_with_pending_sync',result
 detail=client.get(f'/api/documents/{doc}/detail').json
 assert detail['totals']['entities']==2 and detail['totals']['relations']==1
 assert detail['totals']['numeric_facts']==1
 assert all(r['state']=='pending'for r in detail['sync'])
 other=client.post('/api/knowledge-bases',json={'name':'另一个知识库'}).json['id']
 assert client.get(f'/api/documents/{doc}/detail?kb={other}').status_code==400
 packet=client.get('/api/retrieval?q=试样A厚度').json
 assert packet['graph_status']=='unavailable'and packet['numeric_facts'][0]['decimal_value']=='0.100000000000000001'
 export=client.get(f'/api/documents/{doc}/export');assert export.status_code==200
 assert 'deepseek_api_key'not in export.data.decode()
 app.extensions['pipeline'].executor.shutdown(wait=True)

def test_csrf_secrets_and_unsafe_upload(tmp_path):
 app=create_app(tmp_path/'runtime',testing=False);c=app.test_client()
 assert c.post('/api/knowledge-bases',json={'name':'blocked'}).status_code==403
 c.get('/')
 with c.session_transaction()as session:token=session['csrf']
 headers={'X-CSRF-Token':token}
 r=c.post('/api/settings',headers=headers,json={'deepseek_api_key':'test-private-key','neo4j_password':'test-private-password'})
 assert r.status_code==200 and 'test-private'not in r.data.decode()
 assert c.get('/api/settings').json['deepseek_api_key_configured']is True
 bad=c.post('/api/documents',headers=headers,data={'file':(io.BytesIO(b'do not execute'),'bad.exe')});assert bad.status_code==400
 app.extensions['pipeline'].executor.shutdown(wait=True)

def test_real_zvec_persistence_and_scope_isolation(db,tmp_path):
 from steelkg.integrations import VectorIndex
 class Model:
  def get_sentence_embedding_dimension(self):return 4
 class TestEmbedding:
  cfg={'embedding_window_chars':300,'embedding_model':'explicit-test-fixture'};fingerprint='test-dim4'
  def load(self):return Model()
  def embed(self,texts):return [[1.,0.,0.,0.]for _ in texts]
  def passages(self,text,window=300):return [(0,len(text),text)]
 v=VectorIndex(db,tmp_path,TestEmbedding());v.sync('kb-a','doc-a')
 hits=v.search('kb-a','钢铁',3)
 assert len(hits)==1 and hits[0]['chunk_id']=='chunk-a'
 assert v.search('kb-b','钢铁',3)==[]

def test_xlsx_display_precision_and_raw_cell_metadata(tmp_path):
 from openpyxl import Workbook
 w=Workbook();s=w.active;s['A1']='厚度';s['A2']=2.5;s['A2'].number_format='0.000';s['B2']=.012;s['B2'].number_format='0.00%'
 p=tmp_path/'values.xlsx';w.save(p)
 assets=Parser(DEFAULTS,'kb','doc',tmp_path/'assets').parse(p)
 block=assets[0]['structured']
 assert block['rows'][1]==['2.500','1.20%']
 a=next(c for c in block['cell_metadata']if c['coordinate']=='A2')
 assert a['cached_value']=='2.5'and a['number_format']=='0.000'

def test_provider_multimodal_contract_and_decimal_response(tmp_path,monkeypatch):
 from decimal import Decimal
 from steelkg.provider import DeepSeek,ProviderError
 image=tmp_path/'a.png';Image.new('RGB',(20,20)).save(image)
 provider=DeepSeek(DEFAULTS);sent=[]
 def request(method,path,payload):
  sent.append(payload)
  return {'choices':[{'message':{'content':'{"confidence":0.1234567890123456789}'},'finish_reason':'stop'}]}
 monkeypatch.setattr(provider,'_request',request)
 parsed,_,_=provider.json('输出json','转录',[image])
 assert parsed['confidence']==Decimal('0.1234567890123456789')
 assert sent[0]['response_format']=={'type':'json_object'}
 assert sent[0]['messages'][1]['content'][1]['image_url']['url'].startswith('data:image/png;base64,')
 monkeypatch.setattr(provider,'_request',lambda *args:{'choices':[{'message':{'content':'{"cut":'},'finish_reason':'length'}]})
 with pytest.raises(ProviderError)as e:provider.json('json','test')
 assert e.value.raw=='{"cut":'

def test_prepared_indexing_does_not_claim_extraction_complete(tmp_path,monkeypatch):
 app=create_app(tmp_path/'runtime',testing=True);s=app.extensions['store'];p=app.extensions['pipeline'];c=app.test_client()
 class NoGraph:
  def __init__(self,*args):pass
  def sync(self,*args):return {}
 class NoVector:
  def sync(self,*args):return {}
 monkeypatch.setattr('steelkg.pipeline.Neo4jGraph',NoGraph)
 monkeypatch.setattr(app.extensions['services'],'vector',lambda cfg:NoVector())
 doc=c.post('/api/documents',data={'file':(io.BytesIO(TEXT.encode()),'preview.txt')}).json['id']
 job=p.start('steel-default',doc,'prepare');assert wait_job(s,job)['state']=='prepared'
 job=p.start('steel-default',doc,'sync');assert wait_job(s,job)['state']=='prepared'
 assert s.document('steel-default',doc)['status']=='prepared'
 p.executor.shutdown(wait=True)
