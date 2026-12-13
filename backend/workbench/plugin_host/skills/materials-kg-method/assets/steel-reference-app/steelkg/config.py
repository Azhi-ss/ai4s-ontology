from pathlib import Path
import os,json,threading,secrets

ROOT=Path(__file__).resolve().parents[1]
DEFAULTS={
 'deepseek_base_url':'https://api.deepseek.com','deepseek_api_key':'',
 'deepseek_text_model':'deepseek-flash','deepseek_vision_model':'deepseek-flash',
 'neo4j_uri':'bolt://127.0.0.1:7687','neo4j_user':'neo4j','neo4j_password':'','neo4j_database':'neo4j',
 'embedding_model':'BAAI/bge-small-zh-v1.5','embedding_local_path':'','embedding_device':'cpu',
 'chunk_chars':2200,'chunk_overlap':180,'prompt_chars':60000,'memory_chars':5000,
 'confidence_threshold':0.75,'max_pages':300,'max_cells':100000,'max_upload_mb':60,
 'model_timeout':180,'max_retries':2,'max_gap_passes':1,'render_dpi':160,
 'image_tile_side':1500,'image_overlap':100,'embedding_window_chars':300,
}
SECRET_KEYS={'deepseek_api_key','neo4j_password'}

class Settings:
 def __init__(self,root=None):
  self.root=Path(root or ROOT/'runtime').resolve();self.root.mkdir(parents=True,exist_ok=True)
  self.path=self.root/'settings.json';self.lock=threading.RLock()
  envfile=ROOT/'.env'
  if envfile.exists():
   for line in envfile.read_text(encoding='utf-8-sig').splitlines():
    line=line.strip()
    if line and not line.startswith('#')and '='in line:
     key,value=line.split('=',1);os.environ.setdefault(key.strip(),value.strip().strip('"').strip("'"))
  if not(self.root/'session.key').exists():(self.root/'session.key').write_text(secrets.token_hex(32),encoding='ascii')
 def get(self):
  with self.lock:
   values=dict(DEFAULTS)
   for key in values:
    if key.upper()in os.environ:values[key]=self.coerce(key,os.environ[key.upper()])
   if self.path.exists():values.update(json.loads(self.path.read_text(encoding='utf-8')))
   return values
 def coerce(self,key,value):
  default=DEFAULTS[key]
  if isinstance(default,int):return int(value)
  if isinstance(default,float):return float(value)
  return str(value).strip()
 def public(self):
  values=self.get()
  for key in SECRET_KEYS:values[key+'_configured']=bool(values.pop(key,''))
  return values
 def save(self,patch):
  from urllib.parse import urlparse
  with self.lock:
   values=self.get()
   for key,value in patch.items():
    if key not in DEFAULTS:raise ValueError('未知配置项：'+key)
    if key in SECRET_KEYS and value=='':continue
    values[key]=self.coerce(key,value)
   if not 500<=values['chunk_chars']<=6000:raise ValueError('切片长度应为500—6000字符')
   if not 0<=values['chunk_overlap']<values['chunk_chars']//2:raise ValueError('重叠必须小于切片长度的一半')
   if not 0.5<=values['confidence_threshold']<=1:raise ValueError('置信度阈值应为0.5—1')
   if not 15000<=values['prompt_chars']<=120000:raise ValueError('提示词预算应为15000—120000字符')
   url=urlparse(values['deepseek_base_url'])
   if url.scheme not in ['http','https']or not url.hostname:raise ValueError('模型地址须使用HTTP/HTTPS')
   if url.username or url.password or url.query:raise ValueError('模型地址不能包含账号、密码或查询密钥，请使用独立API Key字段')
   if urlparse(values['neo4j_uri']).username or urlparse(values['neo4j_uri']).password:raise ValueError('Neo4j凭据须填写在独立字段中')
   for key,low,high in [('memory_chars',500,12000),('embedding_window_chars',80,1000),('image_tile_side',800,2400),('render_dpi',90,220),('max_pages',1,1000),('max_cells',100,1000000),('model_timeout',10,600),('max_retries',0,3),('max_gap_passes',0,1)]:
    if not low<=values[key]<=high:raise ValueError(f'{key}应为{low}—{high}')
   if not 0<=values['image_overlap']<values['image_tile_side']//3:raise ValueError('图像重叠范围无效')
   temp=self.path.with_suffix('.tmp');temp.write_text(json.dumps(values,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(self.path)
  return self.public()
