"""Offline source format verification and conservative bibliographic deduplication."""
from pathlib import Path
import argparse,json,hashlib,re,unicodedata,xml.etree.ElementTree as ET,sys

def normal(value):return ''.join(c for c in unicodedata.normalize('NFKC',str(value)).casefold()if c.isalnum())
def doi(value):return re.sub(r'^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)','',str(value or'').strip(),flags=re.I).lower()

def verify(path,expected):
 data=path.read_bytes();head=data[:1024].lstrip();detected='unknown'
 if head.startswith(b'%PDF-'):detected='pdf'
 elif re.search(br'<!doctype\s+html|<html\b',head,re.I):detected='html'
 else:
  try:ET.fromstring(data);detected='xml'
  except ET.ParseError:pass
 return dict(path=str(path),bytes=len(data),sha256=hashlib.sha256(data).hexdigest(),detected=detected,expected=expected,format_matches=detected==expected,scope='Header/XML structure only; not authenticity, access permission or semantic review.')

def deduplicate(records):
 groups={}
 for i,row in enumerate(records):
  if not isinstance(row,dict):raise ValueError('Each record must be a JSON object')
  ident=doi(row.get('doi'));title=row.get('title')or row.get('title_discovered');year=row.get('year')or row.get('year_discovered');authors=row.get('authors')or[]
  author=authors[0]if isinstance(authors,list)and authors else row.get('first_author')
  if isinstance(author,dict):author=' '.join(str(author.get(k,''))for k in ['given','family'])
  key='doi:'+ident if ident else 'title:'+normal(title)+'|'+str(year)+'|'+normal(author)if title and year and author else 'unresolved:'+str(i)
  groups.setdefault(key,[]).append(row)
 out=[]
 for key,rows in groups.items():
  conflicts={}
  for field in ['title','year','journal']:
   values=list(dict.fromkeys(str(r[field])for r in rows if r.get(field)is not None))
   if len(values)>1:conflicts[field]=values
  out.append(dict(identity_key=key,discovery_records=rows,field_conflicts=conflicts,review_required=bool(conflicts)))
 return dict(input_count=len(records),candidate_groups=len(out),groups=out,note='Bibliographic identity candidates only; experimental objects are not merged.')

def main():
 if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
 p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command',required=True)
 a=sub.add_parser('verify-file');a.add_argument('path',type=Path);a.add_argument('--expected',choices=['pdf','xml','html'],required=True)
 b=sub.add_parser('deduplicate');b.add_argument('path',type=Path);b.add_argument('--output',type=Path,required=True)
 args=p.parse_args()
 if args.command=='verify-file':
  result=verify(args.path,args.expected);print(json.dumps(result,ensure_ascii=False,indent=2));return 0 if result['format_matches']else 2
 records=json.loads(args.path.read_text(encoding='utf-8-sig'))
 if not isinstance(records,list):p.error('Input must be a JSON array of records')
 result=deduplicate(records)
 if args.output.resolve()==args.path.resolve():p.error('Output must not overwrite the original records')
 args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps({k:v for k,v in result.items()if k!='groups'},ensure_ascii=False));return 0

if __name__=='__main__':raise SystemExit(main())
