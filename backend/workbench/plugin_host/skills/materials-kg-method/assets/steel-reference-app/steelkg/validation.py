import re,math,json
from decimal import Decimal,InvalidOperation
from .store import stable,now,encode

def locate(text,quote):
 if not isinstance(quote,str)or len(quote.strip())<3:raise ValueError('缺少足够的原文证据')
 i=text.find(quote)
 if i>=0:return quote,i,i+len(quote)
 pattern=r'\s+'.join(re.escape(x)for x in quote.split())
 match=re.search(pattern,text)
 if not match:raise ValueError('引文不是当前切片中的连续原文')
 return match.group(),match.start(),match.end()

def decimal_text(value):
 if value is None:return None
 if not isinstance(value,str):raise ValueError('精确数值必须用十进制字符串，不能用浮点JSON数')
 if len(value)>100:raise ValueError('数值过长')
 try:number=Decimal(value)
 except InvalidOperation:raise ValueError('不是合法十进制数')from None
 if not number.is_finite():raise ValueError('不允许NaN或无穷大')
 return value

def score(value,threshold):
 try:n=float(value)
 except (ValueError,TypeError):raise ValueError('置信度无效')from None
 if not math.isfinite(n)or not threshold<=n<=1:raise ValueError('置信度不足或无效')
 return n

class Validator:
 def __init__(self,store,schema,threshold):self.store=store;self.schema=schema;self.threshold=threshold
 def accept(self,payload,chunk,run_id,allowed_existing=None):
  kb=chunk['kb_id'];doc=chunk['document_id'];cid=chunk['id'];text=chunk['text'];accepted={};counts={'entities':0,'relations':0,'attributes':0,'numeric_facts':0,'rejected':0};rejected=[]
  allowed_existing=set(allowed_existing or [])
  def reject(kind,row,exc):rejected.append(dict(kind=kind,candidate=row,reason=str(exc)));counts['rejected']+=1
  def endpoint(ref,c):
   if ref in accepted:return accepted[ref]
   if ref not in allowed_existing:raise ValueError('端点未在本次有效实体目录中提供')
   row=c.execute('SELECT * FROM entities WHERE id=? AND kb_id=?',(ref,kb)).fetchone()
   if not row:raise ValueError('端点不存在或跨知识库')
   return dict(row)
  with self.store.transaction()as c:
   for row in payload.get('entities',[]):
    try:
     if not isinstance(row,dict):raise ValueError('实体不是对象')
     typ=row.get('type');name=str(row.get('name','')).strip();local=row.get('local_id')
     if typ not in self.schema.classes:raise ValueError('实体类型不在v0.4本体中')
     if not name or len(name)>300 or not local or local in accepted:raise ValueError('名称无效或local_id重复')
     quote,start,end=locate(text,row.get('quote'))
     if name not in text:raise ValueError('实体名未出现在当前原文；不可从记忆制造实体')
     conf=score(row.get('confidence'),self.threshold)
     existing=row.get('existing_id')
     if existing:
      previous=endpoint(existing,c)
      if previous['type']!=typ or previous['name']!=name:raise ValueError('跨片对齐的类型或名称不匹配，需人工合并')
      eid=existing
     else:eid=stable(kb,cid,typ,name)
     aliases=[a for a in row.get('aliases',[])if isinstance(a,str)and a in text][:12]
     c.execute('INSERT OR IGNORE INTO entities VALUES(?,?,?,?,?,?,?)',(eid,kb,typ,name,str(row.get('definition',''))[:4000],encode(aliases),now()))
     c.execute('INSERT OR IGNORE INTO mentions VALUES(?,?,?,?,?,?,?,?,?,?)',(stable(eid,cid,quote),kb,eid,doc,cid,quote,start,end,conf,run_id))
     accepted[local]=dict(id=eid,type=typ,name=name);counts['entities']+=1
    except (ValueError,TypeError,KeyError)as exc:reject('entity',row,exc);continue
    for attr in row.get('attributes',[]):
     try:
      prop=attr.get('property')
      if not self.schema.property_allowed(prop,typ):raise ValueError('属性不适用于该实体类型')
      aq,_,_=locate(text,attr.get('quote'));aconf=score(attr.get('confidence',conf),self.threshold)
      dt=self.schema.properties[prop]['datatype_or_vocabulary'];value=attr.get('value')
      if value is None or isinstance(value,(list,dict)):raise ValueError('属性必须是标量值')
      if dt.startswith('enum:')and str(value)not in re.split(r'[|,]',dt[5:]):raise ValueError('属性枚举不合法')
      if dt in ['xsd:integer','xsd:decimal']:
       n={'subject':local,'metric_code':prop,'metric_label':self.schema.properties[prop]['label'],'value_text':str(value),'decimal_value':str(value),'quote':aq,'confidence':aconf,'comparator':'eq','conditions':{'origin':'datatype_attribute'}}
       self._numeric(n,accepted[local],chunk,run_id,c,counts)
      else:
       if isinstance(value,str)and not dt.startswith('enum:')and value not in text:raise ValueError('属性值未在当前来源中出现')
       if dt=='xsd:boolean'and not isinstance(value,bool):raise ValueError('布尔属性必须是true/false')
       c.execute('INSERT OR IGNORE INTO attributes VALUES(?,?,?,?,?,?,?,?)',(stable(eid,prop,encode(value),cid),kb,eid,prop,encode(value),cid,aq,aconf));counts['attributes']+=1
     except (ValueError,TypeError,KeyError)as exc:reject('attribute',attr,exc)
   for row in payload.get('relations',[]):
    try:
     source=endpoint(row.get('source'),c);target=endpoint(row.get('target'),c);typ=row.get('type')
     if not self.schema.relation_allowed(typ,source['type'],target['type']):raise ValueError('关系类型或端点类型不符合本体')
     q,_,_=locate(text,row.get('quote'));conf=score(row.get('confidence'),self.threshold)
     qualifiers=row.get('qualifiers')or{}
     if not isinstance(qualifiers,dict):raise ValueError('关系限定信息须为对象')
     rid=stable(kb,source['id'],typ,target['id'],json.dumps(qualifiers,sort_keys=True,ensure_ascii=False))
     c.execute('INSERT OR IGNORE INTO relations VALUES(?,?,?,?,?,?,?)',(rid,kb,source['id'],target['id'],typ,encode(qualifiers),now()))
     c.execute('INSERT OR IGNORE INTO relation_evidence VALUES(?,?,?,?,?,?,?,?)',(stable(rid,cid,q),kb,rid,cid,doc,q,conf,run_id));counts['relations']+=1
    except (ValueError,TypeError,KeyError)as exc:reject('relation',row,exc)
   for row in payload.get('numeric_facts',[]):
    try:self._numeric(row,endpoint(row.get('subject'),c),chunk,run_id,c,counts)
    except (ValueError,TypeError,KeyError)as exc:reject('numeric',row,exc)
   for row in payload.get('schema_candidates',[]):reject('schema_candidate',row,'超出现有本体，未自动扩展')
   for row in rejected:c.execute('INSERT OR IGNORE INTO reviews VALUES(?,?,?,?,?,?,?,?)',(stable(cid,run_id,row['kind'],encode(row['candidate'])),kb,doc,cid,row['kind'],row['reason'],encode(row['candidate']),now()))
  return dict(counts=counts,accepted_catalog=list({x['id']:x for x in accepted.values()}.values()),rejected=rejected)
 def _numeric(self,row,subject,chunk,run_id,c,counts):
  text=chunk['text'];q,_,_=locate(text,row.get('quote'));conf=score(row.get('confidence'),self.threshold)
  value_text=str(row.get('value_text',''))
  if not value_text or value_text not in q:raise ValueError('数值原文必须完整出现在数值证据中')
  code=row.get('metric_code')or'';label=str(row.get('metric_label','')).strip()
  if code and code not in self.schema.parameters and code not in self.schema.properties:raise ValueError('未知参数/数值属性code，需先复核')
  if not label:raise ValueError('指标名为空')
  if code in self.schema.properties and not self.schema.property_allowed(code,subject['type']):raise ValueError('数值属性不适用于该实体')
  values=[decimal_text(row.get(k))for k in ['decimal_value','lower_value','upper_value']]
  numbers=[]
  for m in re.findall(r'[-+−]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?',value_text):
   try:numbers.append(Decimal(m.replace('−','-')))
   except InvalidOperation:pass
  for v in values:
   if v is not None and Decimal(v)not in numbers:raise ValueError('解析数值不是原文明示数字，禁止推算或换算')
  if values[1]is not None and values[2]is not None and Decimal(values[1])>Decimal(values[2]):raise ValueError('数值范围上下界反转')
  comparator=row.get('comparator','eq')
  if comparator not in ['eq','ge','gt','le','lt','range','approx','not_reported']:raise ValueError('比较符不支持')
  symbols={'ge':['≥','>='],'gt':['>'],'le':['≤','<='],'lt':['<']}
  if comparator in symbols and not any(s in value_text or s in q for s in symbols[comparator]):raise ValueError('比较符缺少原文依据')
  if comparator=='range'and(values[1]is None or values[2]is None):raise ValueError('范围缺少上下界')
  if comparator=='not_reported'and any(v is not None for v in values):raise ValueError('未报告状态不得补数')
  if comparator!='not_reported'and not any(v is not None for v in values):raise ValueError('缺少明示数值')
  unit=str(row.get('unit',''))
  if unit and unit not in text:raise ValueError('单位未在当前来源中出现，未进行猜测或自动换算')
  if unit and code in self.schema.parameters:
   aliases={'℃':'degC','°C':'degC','摄氏度':'degC','μm':'um','µm':'um','m³/s':'m3/s','g/m²':'g/m2','kW·h/t':'kWh/t','%':'%'}
   actual=aliases.get(unit,unit);allowed={aliases.get(u,u)for u in self.schema.parameters[code]['unit_symbols_candidate']}
   if '待定'not in allowed and actual not in allowed:raise ValueError('单位与参数目录的量种/单位候选不一致，需人工核对；未自动换算')
  conditions=row.get('conditions')or{}
  if not isinstance(conditions,dict):raise ValueError('指标条件必须是对象')
  if conditions.get('estimated_from_figure'):raise ValueError('图像估计值不能当作精确指标')
  fid=stable(chunk['kb_id'],subject['id'],code,label,value_text,chunk['id'],q,encode(conditions))
  c.execute('INSERT OR IGNORE INTO numeric_facts VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
   (fid,chunk['kb_id'],subject['id'],chunk['document_id'],chunk['id'],code,label,value_text,*values,comparator,unit,str(row.get('basis','unknown')),encode(conditions),q,conf,run_id))
  counts['numeric_facts']+=1
