import re
from .store import stable

def split_assets(assets,kb,doc,size=2200,overlap=180):
 """Keep paragraph/page attribution and exact source intervals across overlap."""
 chunks=[];chapter='正文';buffer='';segments=[]
 def emit(text,segs):
  if not text.strip():return
  ordinal=len(chunks)
  chunks.append(dict(id=stable(kb,doc,ordinal,text),kb_id=kb,document_id=doc,ordinal=ordinal,chapter=chapter,text=text,segments=segs))
 for asset in assets:
  text=asset.get('text')or'';loc=asset.get('locator',{})
  if not text.strip():continue
  if loc.get('heading_level'):
   if buffer:emit(buffer,segments);buffer='';segments=[]
   chapter=text[:180]
  # A block's own long text is sliced with exact asset offsets.
  pos=0
  while pos<len(text):
   capacity=size-len(buffer)-(1 if buffer else 0)
   if capacity<100 and buffer:
    emit(buffer,segments);buffer='';segments=[];continue
   end=min(len(text),pos+capacity)
   if end<len(text):
    cuts=[m.end()for m in re.finditer(r'[。！？；\n]',text[pos:end])]
    if cuts and cuts[-1]>capacity//2:end=pos+cuts[-1]
   sep='\n'if buffer else'';start=len(buffer)+len(sep);buffer+=sep+text[pos:end]
   segments.append(dict(asset_id=asset['id'],chunk_start=start,chunk_end=len(buffer),asset_start=pos,asset_end=end,locator=loc))
   pos=end
   if len(buffer)>=size-80 or pos<len(text):
    emit(buffer,segments)
    keep=min(overlap,len(buffer));cut=len(buffer)-keep
    newsegs=[]
    for s in segments:
     if s['chunk_end']<=cut:continue
     clipped=max(cut,s['chunk_start']);new=dict(s)
     new.update(chunk_start=clipped-cut,chunk_end=s['chunk_end']-cut,asset_start=s['asset_start']+clipped-s['chunk_start'])
     newsegs.append(new)
    buffer=buffer[cut:]if keep else'';segments=newsegs
 emit(buffer,segments)
 # Last chunk can consist only of overlap; do not index it twice.
 if len(chunks)>1 and chunks[-1]['text']in chunks[-2]['text']:chunks.pop()
 return chunks
