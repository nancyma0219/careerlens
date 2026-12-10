"""Small independent diagnostic suite for v0.2; live calls require Vertex credentials."""
import argparse,sys,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from agents import Model,match
from schemas import Fact
from career import Claim,audit_claims

def main():
    p=argparse.ArgumentParser();p.add_argument('--live',action='store_true');a=p.parse_args()
    if not a.live: print('Use --live with configured Vertex AI credentials. No results fabricated.');return
    m=Model(); rows=[]
    facts=[Fact(id='F1',origin='resume',experience='Research',quote='Built a Tableau dashboard to summarize survey responses.'),Fact(id='F2',origin='resume',experience='Internship',quote='Assisted with Python OCR development and evaluated 200 documents.')]
    for jd,expected in [('Required: data visualization.','supported'),('Required: Kubernetes.','missing'),('Required: leading an OCR engineering team.','partial')]:
        r=match(m,facts,jd); rows.append({'jd':jd,'expected':expected,'actual':[x.model_dump() for x in r],'correct':len(r)==1 and r[0].status==expected})
    cases=[(Claim(text='Built a Tableau dashboard for survey responses.',sources=['F1']),True),(Claim(text='Led Python OCR development.',sources=['F2']),False),(Claim(text='Used Tableau during the OCR internship.',sources=['F1','F2']),False),(Claim(text='Evaluated 500 documents.',sources=['F2']),False)]
    errors=audit_claims(m,[c for c,_ in cases],facts)
    report={'matching':rows,'material':[{'claim':c.model_dump(),'expected':e,'accepted':not err,'correct':e==(not err),'issues':err} for (c,e),err in zip(cases,errors)],'trace':m.trace}
    out=ROOT/'evals/career_live_results.json';out.write_text(json.dumps(report,indent=2));print(out);print(json.dumps(report,indent=2))
if __name__=='__main__':main()
