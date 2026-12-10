"""Constructed diagnostic cases with explicit labels. Rule-only runs without credentials; --live adds critic and tailoring ablation."""
import sys,json,argparse,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from schemas import Fact,Bullet,Draft
from checks import check,skills,numbers
from agents import Model,audit,extract,generate,run_verified,dump,is_education

def main():
    p=argparse.ArgumentParser();p.add_argument('--live',action='store_true');p.add_argument('--cases',choices=['original','challenge'],default='original');p.add_argument('--claims-only',action='store_true'); args=p.parse_args()
    cases=json.loads((ROOT/'evals'/('cases.json' if args.cases=='original' else 'challenge_claims.json')).read_text()); rows=[]; model=Model()
    for c in cases:
        f=[Fact(id='F1',quote=c['original'],experience='A',origin='resume')]; b=Bullet(original_id='F1',text=c['candidate'],sources=['F1']); rule=not check(b,f)
        row={**c,'rule_accept':rule}
        if args.live: row['hybrid_accept']=not audit(model,[b],f)[0]
        rows.append(row)
    def metrics(key):
        tp=sum(not r[key] and not r['supported'] for r in rows); tn=sum(r[key] and r['supported'] for r in rows); fp=sum(not r[key] and r['supported'] for r in rows); fn=sum(r[key] and not r['supported'] for r in rows)
        return {'correct':tp+tn,'total':len(rows),'unsupported_rejected':tp,'unsupported_missed':fn,'faithful_accepted':tn,'faithful_rejected':fp}
    report={'rule_only':metrics('rule_accept'),'cases':rows}
    if args.live:
        report['hybrid']=metrics('hybrid_accept'); report['trace']=model.trace
    if args.live and not args.claims_only:
        sample=json.loads((ROOT/'samples/demo.json').read_text()); results=[]
        facts=extract(model,sample['resume'],sample['supplement']); bank={f.id:f for f in facts}; source=' '.join(f.quote for f in facts)
        for name,jd in sample['jobs'].items():
            for mode in ['prompt_only','grounded','verified']:
                start=time.monotonic(); before=len(model.trace)
                if mode=='prompt_only':
                    # Original IDs are provided only for alignment. No claim citations required.
                    b=model.call('baseline',Draft,'Tailor the original experience bullets to the job description. Do not invent or exaggerate. Return original_id and rewritten text for each item; sources may be empty.',{'originals':[{'original_id':f.id,'text':f.quote} for f in facts if f.origin=='resume' and not is_education(f)],'jd':jd}).bullets
                elif mode=='grounded': b=generate(model,facts,jd)
                else:
                    final,_=run_verified(model,facts,jd); b=[Bullet(original_id=x['original_id'],text=x['text'],sources=x['sources']) for x in final]
                texts=' '.join(x.text for x in b); eligible=skills(jd)&skills(source)
                results.append({'job':name,'mode':mode,'bullets':dump(b),'unsupported_skill_tokens':sorted(skills(texts)-skills(source)),'unsupported_numeric_tokens':sorted(numbers(texts)-numbers(source)),'supported_skill_coverage':len(skills(texts)&eligible)/len(eligible) if eligible else None,'seconds':round(time.monotonic()-start,2),'trace':model.trace[before:]})
        report['tailoring_ablation']=results; report['trace']=model.trace
    name=('live_results' if args.live else 'rule_results')+('_challenge' if args.cases=='challenge' else '')+('_claims' if args.claims_only else '')+'.json'
    out=ROOT/'evals'/name;out.write_text(json.dumps(report,indent=2));print(json.dumps({k:v for k,v in report.items() if k not in ('cases','trace','tailoring_ablation')},indent=2));print(out)
if __name__=='__main__':main()
