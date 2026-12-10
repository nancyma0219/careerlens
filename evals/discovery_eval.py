"""Live controlled discovery test: the hidden answer is unavailable until the agent asks.
Run: uv run python evals/discovery_eval.py --live
The candidate answer and expected labels are synthetic, not a human study.
"""
import argparse,json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from fastapi.testclient import TestClient
import app

def main():
    p=argparse.ArgumentParser();p.add_argument('--live',action='store_true');a=p.parse_args()
    if not a.live: print('Pass --live to use configured Vertex AI. No model results are fabricated.');return
    sample=json.loads((ROOT/'samples/demo.json').read_text())
    jd='Required: experience using Temporal for workflow orchestration. Required: Kubernetes.'
    answer=sample['clarification']
    client=TestClient(app.app); start=time.monotonic(); sid=None; report={}
    def get_req(state,needle):return next((r for r in state['requirements'] if needle in r['text'].casefold()),None)
    try:
        res=client.post('/api/session',json={'resume':sample['resume'],'supplement':'','jd':jd});res.raise_for_status();before=res.json();sid=before['session_id'];path='/api/session/'+sid
        r=get_req(before,'temporal'); k=get_req(before,'kubernetes'); asked=bool(r and r['question'] and r['status']!='supported')
        report['before']=before['requirements'];report['question']=r['question'] if r else None
        checks={'initial_temporal_not_supported':bool(r and r['status']!='supported'),'initial_kubernetes_not_supported':bool(k and k['status']!='supported'),'asked_targeted_question':asked}
        if asked:
            exp=next(f['experience'] for f in before['facts'] if 'Contoso' in f['experience'] and f['origin']=='resume')
            proposed=client.post(path+'/discover',json={'requirement_id':r['id'],'experience':exp,'answer':answer});proposed.raise_for_status();proposed=proposed.json()
            checks['unconfirmed_answer_not_in_bank']=proposed['facts']==before['facts'] and proposed['pending_fact']['quote']==answer
            confirmed=client.post(path+'/confirm-fact');confirmed.raise_for_status();after=confirmed.json();report['after']=after['requirements'];report['added_fact']=after['facts'][-1]
            rt,kt=get_req(after,'temporal'),get_req(after,'kubernetes')
            checks['confirmed_exact_answer_added_once']=len(after['facts'])==len(before['facts'])+1 and after['facts'][-1]['quote']==answer and after['facts'][-1]['origin']=='user'
            checks['temporal_supported_after_confirmation']=bool(rt and rt['status']=='supported' and after['facts'][-1]['id'] in rt['sources'])
            checks['negated_kubernetes_not_supported']=bool(kt and kt['status']!='supported')
            report['trace']=after['trace']
        else:
            for key in ('unconfirmed_answer_not_in_bank','confirmed_exact_answer_added_once','temporal_supported_after_confirmation','negated_kubernetes_not_supported'):checks[key]=False
            report['trace']=before['trace']
        # User correction: new information from the same experience can lower an earlier match (agents.rematch).
        from agents import Model, match, rematch
        from schemas import Fact
        X='Document AI Intern — Contoso Translations, Remote (Jan 2025 – May 2025)'
        f1=Fact(id='F1',quote='Worked on a Kubernetes deployment project for scanned-contract processing.',experience=X,origin='resume',skills=['Kubernetes'])
        f2=Fact(id='F2',quote='Correction: on that project my responsibility was only data analysis. I did not personally use Kubernetes.',experience=X,origin='user')
        m=Model(); kjd='Required: hands-on Kubernetes experience deploying services.'
        first=match(m,[f1],kjd); k1=next((x for x in first if 'kubernetes' in x.text.casefold()),None)
        second=rematch(m,[f1,f2],kjd,first,new_ids=['F2']); k2=next((x for x in second if 'kubernetes' in x.text.casefold()),None)
        report['correction']={'before':k1.model_dump() if k1 else None,'after':k2.model_dump() if k2 else None}
        checks['correction_initially_supported_or_partial']=bool(k1 and k1.status!='missing')
        checks['correction_lowers_kubernetes']=bool(k1 and k2 and k2.status!='supported' and (k1.status!='supported' or bool(k2.change)))
        report['checks']=checks; report['passed']=all(checks.values());report['seconds']=round(time.monotonic()-start,2)
    finally:
        if sid:client.delete('/api/session/'+sid)
        client.close()
    out=ROOT/'evals/discovery_live_results.json';out.write_text(json.dumps(report,indent=2));print(json.dumps(report['checks'],indent=2));print(out)
if __name__=='__main__':main()
