"""Bounded offline lookup of the skill's historical sources and steel schema."""
from pathlib import Path
import argparse,json,sys
ROOT=Path(__file__).resolve().parents[1]

def read(path):return json.loads(path.read_text(encoding='utf-8-sig'))
def main():
 if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('section',choices=['summary','sources','source','schema']);p.add_argument('source_id',nargs='?');p.add_argument('--kind');p.add_argument('--limit',type=int,default=8);args=p.parse_args()
 if not 1<=args.limit<=30:p.error('--limit must be between 1 and 30')
 registry=read(ROOT/'references/source-registry.json');rows=registry['sources'];schema=read(ROOT/'assets/steel-reference-app/data/ontology_v0.4.json')
 if args.section=='summary':
  from collections import Counter
  out=dict(snapshot_date=registry['snapshot_date'],source_records=len(rows),source_kinds=dict(Counter(r['kind']for r in rows)),schema_counts=schema['counts'],note=registry['notice'])
 elif args.section=='source':
  out=next((r for r in rows if r['id']==args.source_id),None)
  if out is None:p.error('Unknown source id; use sources to list namespaced IDs')
  out=dict(out);index=read(ROOT/'references/case-evidence/evidence-index.json')['evidence'];out['selected_evidence']=[e for e in index if e['id']in out.get('evidence_ids',[])]
 elif args.section=='sources':
  if args.kind:rows=[r for r in rows if r['kind']==args.kind]
  out=dict(total=len(rows),items=[{k:r.get(k)for k in ['id','title','status','url','doi','evidence_ids']}for r in rows[:args.limit]],remaining=max(0,len(rows)-args.limit))
 else:
  out=dict(version=schema['schema_version'],status=schema['status'],counts=schema['counts'],example_classes=[{k:r.get(k)for k in ['code','label','iri','project_definition','why_needed','mapping_action','status']}for r in schema['classes'][:args.limit]],note='Steel candidate schema example; not an LFP ontology or expert-validated schema.')
 print(json.dumps(out,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
