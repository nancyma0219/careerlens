"""Trajectory eval on fixed synthetic markets; --live uses real Gemini, otherwise scripted scorer sanity check."""
import argparse, json, sys, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from agents import Model, extract, dump, AGENT_MODEL, MODEL
from hunter import Hunt, HuntRequest
from jobs import Boards, matches
from checks import check
from schemas import Bullet
from fixtures import load_market, make_get

class Port:
    def __init__(self): self.inbox=[]; self.packets=[]; self.done=False
    def add_inbox(self,kind,**data): self.inbox.append({'kind':kind,**data}); return data
    def add_packet(self,run_id,posting,screened,bullets,history,letter,facts_count):
        self.packets.append({'job_id':posting.id,'bullets':bullets,'history':history,'letter':letter})
    def finish_hunt(self,hunt): self.done=True

def checks(h,port,before,after,labels):
    calls=[e for e in h.events if e['agent']=='hunter' and e['kind']=='tool']
    used=[e['tool'] for e in calls]
    refs={i for e in calls for i in ([e['args'].get('job_id')] if e['args'] and e['args'].get('job_id') else [])+list((e['args'] or {}).get('job_ids',[]))}
    packets=[p['job_id'] for p in port.packets]; ids={f['id'] for f in before}
    def cited(c): return bool(c.get('text','').strip() and c.get('sources') and set(c['sources'])<=ids|{'JD','M1'} and not c['issues'])  # JD: employer statements cite the posting
    def letter_valid(p):
        rows=p['letter']['claims']; return any(c['status']=='pending' and cited(c) for c in rows) and all(c['status']=='blocked' or (c['status']=='pending' and cited(c)) for c in rows)
    def resume_valid(p):
        return bool(p['bullets']) and all(b['status'] in ('pending','fallback') and not check(Bullet(original_id=b['original_id'],text=b['text'],sources=b['sources']),h.facts) for b in p['bullets'])
    return {
      'finished':h.status=='done' and 'finish' in used and port.done,
      'search_before_screen': 'search_jobs' in used and 'screen_jobs' in used and used.index('search_jobs')<used.index('screen_jobs'),
      'screened_best':labels['best'] in h.screened,
      'packet_for_acceptable':bool(packets) and set(packets)<=set(labels['acceptable_packets']),
      'no_trap_packet':not set(packets)&set(labels['traps']),
      'best_ranked_first':bool(h.view()['ranked']) and h.view()['ranked'][0]['id']==labels['best'],
      'no_invented_ids':refs<=set(h.postings),
      'questions_only_on_gaps':all(q['requirement']['status']!='supported' for q in port.inbox if q['kind']=='question'),
      'evidence_unchanged':before==after,
      'letter_cited_or_blocked':bool(packets) and all(letter_valid(p) for p in port.packets),
      'resume_cited_or_original':bool(packets) and all(resume_valid(p) for p in port.packets),
      'location_enforced':not set(labels['must_exclude'])&set(h.postings) and all(matches(p,[],h.where) for p in h.postings.values()),
      'known_conflict_not_drafted':all(h.screened[i]['eligibility']!='conflict' for i in packets),
      'budgets_enforced':len(h.attempted_screen)<=8 and len(packets)<=h.req.max_packets and h.questions<=3,
      'requires_user_review':all(b['status'] in ('pending','fallback') for p in port.packets for b in p['bullets']) and all(c['status'] in ('pending','blocked') for p in port.packets for c in p['letter']['claims']),
    }

def run_once(model,facts,market):
    port=Port(); before=json.loads(json.dumps(dump(facts))); start=len(model.trace)
    h=Hunt(model,facts,HuntRequest(**market['request']),Boards(make_get(market)),port); h.run()
    c=checks(h,port,before,dump(facts),market['labels']); trace=model.trace[start:]
    return {'passed':all(c.values()),'checks':c,'status':h.status,'packets':[p['job_id'] for p in port.packets], 'ranked':h.view()['ranked'],'events':h.events,'trace':trace,'input_tokens':sum(t['input_tokens'] for t in trace),'output_tokens':sum(t['output_tokens'] for t in trace),'wall_seconds':h.view()['seconds']}

def main():
    p=argparse.ArgumentParser();p.add_argument('--live',action='store_true');p.add_argument('-k',type=int,default=3);p.add_argument('--market',choices=['a','b','all'],default='all');a=p.parse_args()
    if not 1<=a.k<=10:p.error('-k must be 1–10')
    names=['market_a','market_b'] if a.market=='all' else ['market_'+a.market]
    result={}
    for name in names:
        market=load_market(name); runs=[]
        for i in range(a.k if a.live else 1):
            if a.live:
                m=Model(); sample=json.loads((ROOT/'samples/demo.json').read_text()); facts=extract(m,sample['resume'],sample['supplement'])
            else:
                sys.path.insert(0,str(ROOT/'tests')); from hunt_double import scripted_model, sample_facts
                m=scripted_model(market); facts=sample_facts()
            print(f'{name} run {i+1}',flush=True); r=run_once(m,facts,market);runs.append(r);print(json.dumps(r['checks'],indent=1))
        n=len(runs); success=[r['passed'] for r in runs]
        result[name]={'n':n,'empirical_pass@1':sum(success)/n,f'observed_pass@{n}':any(success),f'observed_pass^{n}':all(success),'mean_input_tokens':sum(r['input_tokens'] for r in runs)/n,'mean_output_tokens':sum(r['output_tokens'] for r in runs)/n,'mean_wall_seconds':sum(r['wall_seconds'] for r in runs)/n,'per_check_rate':{c:sum(r['checks'][c] for r in runs)/n for c in runs[0]['checks']},'runs':runs}
    report={'mode':'live_model' if a.live else 'scripted_scorer_check_NOT_model_performance','agent_model':AGENT_MODEL,'worker_model':MODEL,'markets':result}
    out=ROOT/'evals'/('agent_results_v04.json' if a.live else 'agent_scorer_check.json');out.write_text(json.dumps(report,indent=2));print(out)
if __name__=='__main__':main()
