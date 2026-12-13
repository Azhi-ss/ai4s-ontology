import json,re,hashlib
from pathlib import Path
from .config import ROOT

class Ontology:
 def __init__(self,path=None):
  self.path=Path(path or ROOT/'data/ontology_v0.4.json')
  self.raw=json.loads(self.path.read_text(encoding='utf-8'))
  self.sha256=hashlib.sha256(self.path.read_bytes()).hexdigest()
  self.classes={r['code']:r for r in self.raw['classes']}
  self.relations={r['code']:r for r in self.raw['object_properties']}
  self.properties={r['code']:r for r in self.raw['data_properties']}
  self.parameters={r['code']:r for key in ['parameter_definitions_v03','parameter_definitions_v04']for r in self.raw.get(key,[])}
  self.extensions={}
  for key in ['endpoint_extensions_v03','endpoint_extensions_v04']:
   for r in self.raw.get(key,[]):self.extensions.setdefault(r['code'],set()).update(r['add_source_classes'])
 def ancestors(self,code):
  seen=set()
  while code and code not in seen:
   seen.add(code);code=self.classes.get(code,{}).get('local_parent')
  return seen
 def allowed(self,actual,expected):return bool(self.ancestors(actual)&set(expected))
 def relation_allowed(self,code,source_type,target_type):
  r=self.relations.get(code)
  return bool(r and self.allowed(source_type,set(r['allowed_source_classes'])|self.extensions.get(code,set()))and self.allowed(target_type,r['allowed_target_classes']))
 def property_allowed(self,code,typ):
  return code in self.properties and self.allowed(typ,self.properties[code]['owner_classes'])
 def compact(self):
  return dict(version=self.raw['schema_version'],sha256=self.sha256,
   entity_types=[dict(code=k,name=r['label'],definition=r['project_definition'],parent=r.get('local_parent'))for k,r in self.classes.items()],
   relation_types=[dict(code=k,name=r['label'],source=sorted(set(r['allowed_source_classes'])|self.extensions.get(k,set())),target=r['allowed_target_classes'])for k,r in self.relations.items()],
   properties=[dict(code=k,name=r['label'],owners=r['owner_classes'],datatype=r['datatype_or_vocabulary'])for k,r in self.properties.items()],
   parameter_catalog=[dict(code=k,name=r['label'],definition=r['operational_definition'],units=r['unit_symbols_candidate'])for k,r in self.parameters.items()])
 def packet(self,text,budget):
  """Always include complete type/predicate index; detail relevant parameter definitions."""
  packet=self.compact()
  # Parameters are instances, not property labels. Preserve all names but limit definitions.
  for r in packet['parameter_catalog']:
   if r['name']not in text and r['code'].lower()not in text.lower():r.pop('definition',None)
  encoded=json.dumps(packet,ensure_ascii=False,separators=(',',':'))
  if len(encoded)>budget:
   for r in packet['entity_types']:r['definition']=r['definition'][:70]
   encoded=json.dumps(packet,ensure_ascii=False,separators=(',',':'))
  if len(encoded)>budget:raise ValueError('本体包超出上下文预算，请提高提示词预算；未静默截断本体')
  return encoded
