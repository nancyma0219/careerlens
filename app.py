import json, os, secrets, time, threading, html
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field
from agents import Model, extract, match, run_verified, audit, dump, tracing_enabled, rematch
from schemas import Fact, Bullet

ROOT=Path(__file__).parent
app=FastAPI(title='CareerLens')
@app.middleware('http')
async def private_responses(request,call_next):
    response=await call_next(request)
    response.headers['Cache-Control']='no-store'
    response.headers['Referrer-Policy']='no-referrer'
    response.headers['X-Content-Type-Options']='nosniff'
    return response
sessions={}; lock=threading.RLock(); TTL=3600
class Start(BaseModel):
    resume: str=Field(min_length=10,max_length=20000)
    supplement: str=Field(default='',max_length=20000)
    jd: str=Field(default='',max_length=12000)  # optional: the hunt agent can find jobs instead
class Answer(BaseModel):
    requirement_id:str
    experience:str=Field(max_length=200)
    answer:str=Field(min_length=3,max_length=2000)
class Approval(BaseModel):
    original_id:str
    action:str
    text:str|None=Field(default=None,max_length=2000)
    sources:list[str]|None=None
    revision:int
class Revision(BaseModel):
    revision:int
class NewJob(BaseModel):
    jd:str=Field(min_length=5,max_length=12000)

def get(sid):
    with lock:
        s=sessions.get(sid)
        if not s or time.time()-s['last']>TTL:
            if s: cancel_session(s)
            sessions.pop(sid,None); raise HTTPException(404,'Session expired. Start again.')
        s['last']=time.time(); return s

def new_session(facts,requirements,jd,resume,model):
    return {'facts':facts,'requirements':requirements,'jd':jd,'job':None,'resume':resume,'model':model,'bullets':[],'history':[],'revision':0,'basis':0,
            'supplement':'','last':time.time(),'mutex':threading.RLock(),'pending_fact':None,'inbox':[],'packets':{},'hunts':{},'active_hunt':None,
            'tracker':{},'seen_jobs':set(),'watch':None,'deleted':False,'docs':{}}

def cancel_session(s):
    s['deleted']=True
    for h in list(s['hunts'].values()): h.cancel.set()

def snapshot(s):
    return {'facts':dump(s['facts']),'requirements':dump(s['requirements']),'bullets':s['bullets'],'history':s['history'],'trace':list(s['model'].trace),'revision':s['revision'],'pending_fact':s.get('pending_fact'),'jd':s['jd'],'job':s.get('job'),'resume':s['resume'],'supplement':s['supplement'],'material':s.get('material') if s.get('material',{}).get('revision')==s['basis'] else None,
            'docs':current_docs(s),'inbox_new':sum(i['status']=='new' for i in s.get('inbox',[])),'active_hunt':s.get('active_hunt'),'last_hunt':next(reversed(s['hunts']),None),'tracing_configured':tracing_enabled()}

def current_docs(s):
    """Documents stay valid while the evidence bank and target job are unchanged."""
    return {k:d for k,d in s.get('docs',{}).items() if d.get('basis')==s['basis']}

def fail(e):
    # Don't disclose provider errors or candidate data to public callers.
    if isinstance(e,HTTPException): raise e
    if type(e) is ValueError: raise HTTPException(422,str(e)[:250])
    raise HTTPException(502,'Model request failed. Check local credentials/model configuration and retry.')

@app.get('/')
def home(): return FileResponse(ROOT/'index.html')
@app.get('/sample')
def sample(): return json.loads((ROOT/'samples/demo.json').read_text())
class ResumeFile(BaseModel):
    filename:str=Field(max_length=200)
    data:str=Field(max_length=7_000_000)
@app.post('/api/resume-file')
def resume_file(req:ResumeFile):
    from resume_file import read_resume_file
    try: return read_resume_file(req.filename, req.data)
    except ValueError as e: raise HTTPException(400,str(e))
    except Exception: raise HTTPException(400,'This file could not be read. Try another format, or paste the text.')
@app.get('/health')
def health(): return {'status':'ok'}
@app.post('/api/session')
def start(req:Start):
    try:
        sid=secrets.token_urlsafe(32); model=Model(); model.session=sid; facts=extract(model,req.resume,req.supplement)
        requirements=match(model,facts,req.jd) if req.jd.strip() else []
        s=new_session(facts,requirements,req.jd.strip(),req.resume,model); s['supplement']=req.supplement
        with lock:
            for key in list(sessions):
                if time.time()-sessions[key]['last']>TTL:
                    cancel_session(sessions[key]); sessions.pop(key,None)
            if len(sessions)>=100: raise HTTPException(503,'Too many active sessions.')
            sessions[sid]=s
        return {'session_id':sid,**snapshot(s)}
    except Exception as e: fail(e)
@app.get('/api/session/{sid}')
def state(sid:str):
    s=get(sid)
    with s['mutex']: return snapshot(s)
@app.delete('/api/session/{sid}')
def clear(sid:str):
    with lock:
        s=sessions.pop(sid,None)
        if s: cancel_session(s)
    return {'ok':True}
@app.get('/api/session/{sid}/passport')
def passport(sid:str):
    s=get(sid)
    with s['mutex']:
        return {'format':'careerlens-passport-v1','resume':s['resume'],'supplement':s['supplement'],
                'confirmed_notes':[{'experience':f.experience,'quote':f.quote} for f in s['facts'] if f.origin=='user']}

@app.post('/api/session/{sid}/discover')
def discover(sid:str,req:Answer):
    s=get(sid)
    with s['mutex']:
        if s['pending_fact']: raise HTTPException(409,'Confirm or discard your pending evidence first.')
        if not any(r.id==req.requirement_id and r.question for r in s['requirements']): raise HTTPException(400,'Unknown discovery question.')
        if req.experience not in {f.experience for f in s['facts'] if f.origin=='resume'}: raise HTTPException(400,'Select an existing experience.')
        # Store the user's exact words; never convert a guess into an asserted fact.
        s['pending_fact']={'quote':req.answer.strip(),'experience':req.experience,'requirement_id':req.requirement_id}
        return snapshot(s)
@app.post('/api/session/{sid}/discard-fact')
def discard_fact(sid:str):
    s=get(sid)
    with s['mutex']:
        s['pending_fact']=None
        return snapshot(s)

@app.post('/api/session/{sid}/confirm-fact')
def confirm(sid:str):
    s=get(sid)
    with s['mutex']:
        p=s.get('pending_fact')
        if not p: raise HTTPException(409,'No pending fact.')
        try:
            if any(f.quote==p['quote'] and f.experience==p['experience'] for f in s['facts']): raise HTTPException(409,'That evidence already exists. Discard the pending answer.')
            new=Fact(id=f'F{len(s["facts"])+1}',quote=p['quote'],experience=p['experience'],origin='user',skills=[])
            bank=s['facts']+[new]; requirements=(rematch(s['model'],bank,s['jd'],s['requirements'],new_ids=[new.id]) if s['requirements'] else match(s['model'],bank,s['jd'])) if s['jd'] else []
            s.update(facts=bank,requirements=requirements,pending_fact=None,bullets=[],history=[],revision=s['revision']+1,basis=s['basis']+1)
            for item in s['inbox']:
                if item['id']==p.get('inbox_id'): item.update(status='done',answered_fact=new.id)
            return snapshot(s)
        except Exception as e: fail(e)
@app.post('/api/session/{sid}/job')
def new_job(sid:str,req:NewJob):
    s=get(sid)
    with s['mutex']:
        try:
            requirements=match(s['model'],s['facts'],req.jd)
            s.update(jd=req.jd,job=None,requirements=requirements,bullets=[],history=[],pending_fact=None,revision=s['revision']+1,basis=s['basis']+1)
            return snapshot(s)
        except Exception as e: fail(e)
@app.post('/api/session/{sid}/generate')
def generate(sid:str):
    s=get(sid)
    with s['mutex']:
        if not s['jd']: raise HTTPException(409,'Choose a job first: paste a JD, open an application packet, or run the hunt agent.')
        try:
            b,h=run_verified(s['model'],s['facts'],s['jd'],s['requirements']); s.update(bullets=b,history=h,revision=s['revision']+1)
            return snapshot(s)
        except Exception as e: fail(e)
@app.post('/api/session/{sid}/review')
def review(sid:str,req:Approval):
    s=get(sid)
    with s['mutex']:
        if req.revision!=s['revision']: raise HTTPException(409,'Stale revision; refresh first.')
        b=next((x for x in s['bullets'] if x['original_id']==req.original_id),None)
        if not b: raise HTTPException(404,'Unknown bullet.')
        if req.action=='approve':
            if b['status']=='fallback' or not b.get('text'): raise HTTPException(400,'Fallback preserves the original.')
            b['status']='approved'
        elif req.action=='reject':
            if b['status']!='fallback': b['status']='rejected'
        elif req.action=='edit':
            if not req.text or not req.sources: raise HTTPException(400,'Edited text and evidence IDs required.')
            candidate=Bullet(original_id=b['original_id'],text=req.text,sources=req.sources)
            try: issues=audit(s['model'],[candidate],s['facts'])[0]
            except Exception as e: fail(e)
            s['history'].append({'round':'manual edit','original_id':b['original_id'],'text':req.text,'sources':req.sources,'issues':issues})
            if issues:
                b['status']='rejected'; s['revision']+=1
                return {**snapshot(s),'edit_errors':issues}
            b.update(text=req.text,sources=req.sources,status='pending')
        else: raise HTTPException(400,'Unknown action.')
        s['revision']+=1
        return snapshot(s)

def render_resume(s):
    if not s['bullets']: raise HTTPException(409,'Generate proposals first.')
    if any(b['status']=='pending' for b in s['bullets']): raise HTTPException(409,'Review every proposal before export.')
    # Preserve the entire original document, including unextracted sections. Replace exact
    # unique original spans only; ambiguity fails closed to original text.
    text=s['resume']; report=[]; edits=[]
    for b in s['bullets']:
        applied=False
        if b['status']=='approved' and text.count(b['original'])==1:
            pos=text.index(b['original']); edits.append((pos,pos+len(b['original']),b)); applied=True
        report.append({**b,'applied':applied})
    # Prevent overlapping spans; all positions are from the original source.
    valid=[]
    for start,end,b in edits:
        if any(start<e and end>a for a,e,_ in edits if (a,e)!=(start,end)) or sum((a,e)==(start,end) for a,e,_ in edits)>1:
            next(x for x in report if x['original_id']==b['original_id'])['applied']=False
        else: valid.append((start,end,b))
    for start,end,b in sorted(valid,key=lambda x:x[0],reverse=True): text=text[:start]+b['text']+text[end:]
    return text,report
@app.get('/api/session/{sid}/export')
def export(sid:str):
    s=get(sid)
    with s['mutex']:
        text,report=render_resume(s)
        return {'resume':text,'report':report,'evidence':dump(s['facts'])}
@app.get('/api/session/{sid}/print',response_class=HTMLResponse)
def printable(sid:str):
    s=get(sid)
    with s['mutex']:
        text,_=render_resume(s)
        return '<!doctype html><meta charset="utf-8"><title>CareerLens resume</title><style>body{max-width:760px;margin:40px auto;font:15px/1.5 Georgia,serif;padding:20px}pre{white-space:pre-wrap;font:inherit}@media print{button{display:none}}</style><button onclick="window.print()">Print / Save PDF</button><pre>'+html.escape(text)+'</pre>'

# Career workspace extensions. All artifacts share the same session evidence bank.
from career import Compare, MaterialRequest, InterviewAnswer, Feedback, compare_jobs, material, interview_plan, Claim, audit_claims
class MaterialApproval(BaseModel):
    artifact_id:str
    claim_id:int
    approve:bool

@app.post('/api/session/{sid}/compare')
def compare(sid:str,req:Compare):
    s=get(sid)
    with s['mutex']:
        try: return {'jobs':compare_jobs(s['model'],s['facts'],req.jobs,req.preferred_weight,req.preferences),'revision':s['revision']}
        except Exception as e: fail(e)

@app.post('/api/session/{sid}/material')
def make_material(sid:str,req:MaterialRequest):
    s=get(sid)
    with s['mutex']:
        try:
            if not s['jd']: raise HTTPException(409,'Choose a job first.')
            result=material(s['model'],s['facts'],s['jd'],req); result.update(id=secrets.token_urlsafe(16),kind=req.kind,revision=s['basis'])
            s['material']=result; return result
        except Exception as e: fail(e)

def current_material(s,artifact_id):
    a=s.get('material')
    # Drafts stay valid while the evidence bank and target job are unchanged (bullet reviews don't invalidate them).
    if not a or a['id']!=artifact_id or a['revision']!=s['basis']: raise HTTPException(409,'Material is stale; generate again.')
    return a

@app.post('/api/session/{sid}/material/review')
def material_review(sid:str,req:MaterialApproval):
    s=get(sid)
    with s['mutex']:
        a=current_material(s,req.artifact_id); c=next((c for c in a['claims'] if c['id']==req.claim_id),None)
        if c is None: raise HTTPException(404,'Unknown claim.')
        if c['issues']: raise HTTPException(400,'Blocked claim cannot be approved.')
        c['status']='approved' if req.approve else 'rejected'; return a

class MaterialEdit(BaseModel):
    artifact_id:str
    claim_id:int
    text:str=Field(min_length=1,max_length=2000)
    sources:list[str]=Field(min_length=1,max_length=25)

@app.post('/api/session/{sid}/material/edit')
def edit_material(sid:str,req:MaterialEdit):
    s=get(sid)
    with s['mutex']:
        a=current_material(s,req.artifact_id)
        c=next((c for c in a['claims'] if c['id']==req.claim_id),None)
        if c is None: raise HTTPException(404,'Unknown claim.')
        bank=s['facts']+[Fact(**f) for f in a.get('context_evidence',[])]
        try: issues=audit_claims(s['model'],[Claim(text=req.text,sources=req.sources)],bank)[0]
        except Exception as e: fail(e)
        c.update(text=req.text,sources=req.sources,issues=issues,status='blocked' if issues else 'pending')
        a['history'].append({'round':'manual edit','text':req.text,'issues':issues})
        return a

@app.get('/api/session/{sid}/material/{artifact_id}/export')
def material_export(sid:str,artifact_id:str):
    s=get(sid)
    with s['mutex']:
        a=current_material(s,artifact_id)
        if any(c['status']=='pending' for c in a['claims']): raise HTTPException(409,'Review all claims first.')
        accepted=[c for c in a['claims'] if c['status']=='approved' and not c['issues']]
        if not accepted: raise HTTPException(409,'No approved sentences to export. Generate again or review your draft.')
        return {'text':' '.join(c['text'] for c in accepted),'claims':accepted,'context_evidence':a.get('context_evidence',[]),'evidence':dump(s['facts'])}

@app.post('/api/session/{sid}/interview')
def plan_interview(sid:str):
    s=get(sid)
    with s['mutex']:
        try:
            if not s['jd']: raise HTTPException(409,'Choose a job first.')
            s['interview']={'revision':s['basis'],'questions':interview_plan(s['model'],s['facts'],s['requirements'],s['jd'])}; return s['interview']
        except Exception as e: fail(e)

@app.post('/api/session/{sid}/interview/answer')
def coach(sid:str,req:InterviewAnswer):
    s=get(sid)
    with s['mutex']:
        p=s.get('interview')
        if not p or p['revision']!=s['basis'] or req.index>=len(p['questions']): raise HTTPException(409,'Generate a current interview plan first.')
        try: return s['model'].call('interview_feedback',Feedback,'Coach the candidate on clarity, technical reasoning, and consistency with known evidence. Distinguish new unconfirmed information from contradictions. Do not assign hiring probabilities or automatically add facts. Ask one useful follow-up.',{'question':p['questions'][req.index],'answer':req.answer,'facts':dump(s['facts']),'jd':s['jd']})
        except Exception as e: fail(e)

# ---------------------------------------------------------------------------
# Hunt agent, inbox and tracker. The agent runs in a background thread; the page polls.
import copy
from hunter import Hunt, HuntRequest
from jobs import Boards, load_directory, search, fetch_url, search_market, adzuna_enabled
from schemas import Requirement
from fixtures import load_market, make_get
from location import Where, from_text
BOARDS=Boards()
MAX_ACTIVE_HUNTS=3
HUNT_SLOTS=threading.BoundedSemaphore(MAX_ACTIVE_HUNTS)
STAGES=['saved','drafted','applied','interviewing','offer','closed']

class SessionPort:
    """What a background hunt may change in a session: inbox, packets, tracker. Nothing else."""
    def __init__(self,s): self.s=s
    def add_inbox(self,kind,**data):
        with self.s['mutex']:
            if self.s['deleted']: return None
            if kind=='question' and any(i['kind']=='question' and i.get('job_id')==data.get('job_id') and i['requirement']['id']==data['requirement']['id'] for i in self.s['inbox']): return None
            item={'id':secrets.token_urlsafe(6),'kind':kind,'status':'new','created':time.time(),**data}
            self.s['inbox'].insert(0,item); return item
    def track(self,p,stage=None,coverage=None):
        with self.s['mutex']:
            if self.s['deleted']: return
            row=self.s['tracker'].setdefault(p.id,{**p.brief(),'stage':'saved','coverage':None})
            if coverage is not None: row['coverage']=coverage
            if stage and STAGES.index(stage)>STAGES.index(row['stage']): row['stage']=stage
    def add_packet(self,run_id,posting,screened,bullets,history,letter,facts_count,docs=None):
        with self.s['mutex']:
            if self.s['deleted']: return
            pid=secrets.token_urlsafe(6)
            self.s['packets'][pid]={'id':pid,'run_id':run_id,'job':posting.brief(),'jd':posting.text,'requirements':screened['requirements'],'coverage':screened['coverage'],
                'required_gaps':screened['required_gaps'],'bullets':bullets,'history':history,'letter':letter,'docs':docs or {},'facts_count':facts_count,'created':time.time()}
        self.track(posting,'drafted',screened['coverage'])
        self.add_inbox('packet',run_id=run_id,packet_id=pid,job=posting.brief(),coverage=screened['coverage'],
            verified=sum(b['status']=='pending' for b in bullets),kept=sum(b['status']=='fallback' for b in bullets))
    def finish_hunt(self,hunt):
        if self.s['deleted']: return
        v=hunt.view()
        for card in v['ranked'][:5]: self.track(hunt.postings[card['id']],coverage=card['coverage'])
        self.add_inbox('shortlist',run_id=hunt.id,summary=hunt.summary or hunt.error,ranked=[{k:c[k] for k in ('id','company','title','location','url','coverage','required_coverage','required_gaps','eligibility','conflicts','eligibility_notes','incomplete','fictional')} for c in v['ranked'][:5]],found=v['found'],status_text=hunt.status,demo_market=hunt.req.demo_market)
        with self.s['mutex']:
            self.s['seen_jobs'].update(hunt.postings)
            if not hunt.req.demo_market and (hunt.search_params.get('companies') or hunt.search_params.get('mode')=='market'): self.s['watch']=hunt.search_params
            pass # worker clears active_hunt after settlement

@app.get('/api/companies')
def companies(): return {'companies':load_directory(),'adzuna':adzuna_enabled()}
class CompanyCheck(BaseModel):
    names:list[str]=Field(max_length=15)
@app.post('/api/companies/check')
def companies_check(req:CompanyCheck):
    from jobs import check_company
    names=[n.strip()[:80] for n in dict.fromkeys(req.names) if n.strip()][:15]
    with ThreadPoolExecutor(max_workers=8) as pool:  # parallel fan-out
        return {'companies':list(pool.map(lambda n: check_company(BOARDS,n),names))}

@app.post('/api/session/{sid}/hunt')
def start_hunt(sid:str,req:HuntRequest):
    s=get(sid)
    with s['mutex']:
        if req.demo_market:
            # Real model on explicitly selected synthetic job data; no live board calls.
            fixture=load_market(); req=req.model_copy(update={'mode':'companies','companies':fixture['request']['companies'],'location':'New York','where':Where(scope='city',value='New York'),'keywords':fixture['request']['keywords']})
        if s['deleted']: raise HTTPException(404,'Session deleted.')
        if s['active_hunt']: raise HTTPException(409,'A hunt is already running for this session.')
        if req.mode=='companies' and not req.companies: raise HTTPException(422,'List at least one company, or choose another search mode.')
        if not HUNT_SLOTS.acquire(blocking=False): raise HTTPException(503,'Too many hunts running right now; try again shortly.')
        boards=Boards(make_get(fixture)) if req.demo_market else BOARDS
        h=Hunt(s['model'],s['facts'],req,boards,SessionPort(s),market_get=boards.get); h.resume_text=s['resume']; s['hunts'][h.id]=h; s['active_hunt']=h.id
        h.log('system','plan',f'Started with {len(s["facts"])} evidence items. Goal: {req.goal}')
    def worker():
        if s['deleted']: h.cancel.set()
        try: h.run()
        finally:
            with s['mutex']:
                if s['active_hunt']==h.id: s['active_hunt']=None
            HUNT_SLOTS.release()
    try: threading.Thread(target=worker,daemon=True,name='hunt-'+h.id).start()
    except Exception:
        with s['mutex']: s['active_hunt']=None
        HUNT_SLOTS.release(); raise
    return h.view()

@app.post('/api/session/{sid}/hunt/{rid}/cancel')
def cancel_hunt(sid:str,rid:str):
    s=get(sid); h=s['hunts'].get(rid)
    if not h: raise HTTPException(404,'Unknown hunt.')
    if h.status=='running': h.cancel.set()
    return h.view()

@app.get('/api/session/{sid}/hunt/{rid}')
def hunt_state(sid:str,rid:str):
    s=get(sid); h=s['hunts'].get(rid)
    if not h: raise HTTPException(404,'Unknown hunt.')
    return {**h.view(),'inbox_new':sum(i['status']=='new' for i in s['inbox']),'trace':list(s['model'].trace)}

@app.get('/api/session/{sid}/inbox')
def inbox(sid:str):
    s=get(sid)
    with s['mutex']:
        packets={k:{**{x:v[x] for x in ('id','job','coverage','required_gaps','created')},'stale':v['facts_count']!=len(s['facts'])} for k,v in s['packets'].items()}
        return {'items':s['inbox'],'packets':packets,'tracker':sorted(s['tracker'].values(),key=lambda r:-(r['coverage'] or 0)),'watch':s['watch'],'stages':STAGES}

class InboxAnswer(BaseModel):
    experience:str=Field(max_length=200)
    answer:str=Field(min_length=3,max_length=2000)

@app.post('/api/session/{sid}/inbox/{iid}/answer')
def answer_question(sid:str,iid:str,req:InboxAnswer):
    s=get(sid)
    with s['mutex']:
        item=next((i for i in s['inbox'] if i['id']==iid and i['kind']=='question'),None)
        if not item or item['status']!='new': raise HTTPException(404,'Question is not open.')
        if s['pending_fact']: raise HTTPException(409,'Confirm or discard your pending evidence first.')
        if req.experience not in {f.experience for f in s['facts'] if f.origin=='resume'}: raise HTTPException(400,'Select an existing experience.')
        # The answer is held as the candidate's exact words until they confirm it.
        s['pending_fact']={'quote':req.answer.strip(),'experience':req.experience,'requirement_id':item['requirement']['id'],'inbox_id':iid,'job':item['job']}
        return snapshot(s)

@app.post('/api/session/{sid}/inbox/{iid}/dismiss')
def dismiss(sid:str,iid:str):
    s=get(sid)
    with s['mutex']:
        for i in s['inbox']:
            if i['id']==iid: i['status']='done'
        return {'ok':True}

@app.post('/api/session/{sid}/packets/{pid}/open')
def open_packet(sid:str,pid:str):
    """Load a packet into the workbench, where the existing approval and export gates apply."""
    s=get(sid)
    with s['mutex']:
        p=s['packets'].get(pid)
        if not p: raise HTTPException(404,'Unknown packet.')
        if p['facts_count']!=len(s['facts']): raise HTTPException(409,'Evidence changed since this packet was drafted. Re-screen the job and prepare a new draft.')
        basis=s['basis']+1
        s.update(jd=p['jd'],job=p['job'],requirements=[Requirement(**r) for r in p['requirements']],bullets=copy.deepcopy(p['bullets']),history=copy.deepcopy(p['history']),
                 pending_fact=None,revision=s['revision']+1,basis=basis,material={**copy.deepcopy(p['letter']),'id':secrets.token_urlsafe(16),'kind':'cover_letter','revision':basis},
                 docs={k:{**copy.deepcopy(d),'basis':basis} for k,d in p.get('docs',{}).items()})
        for i in s['inbox']:
            if i.get('packet_id')==pid: i['status']='done'
        return {**snapshot(s),'material':s['material']}

class Rescreen(BaseModel):
    run_id:str
    job_id:str

@app.post('/api/session/{sid}/rescreen')
def rescreen(sid:str,req:Rescreen):
    """Re-match one screened job after the candidate added evidence. Coverage is recomputed in code."""
    s=get(sid); h=s['hunts'].get(req.run_id)
    if not h or req.job_id not in h.postings: raise HTTPException(404,'Unknown job.')
    if not h.settled: raise HTTPException(409,'Wait for the hunt to finish.')
    with s['mutex']:
        h.facts=list(s['facts'])
        prior=h.screened.get(req.job_id)
        try: result=h.screen_one(req.job_id,previous=prior['requirements'] if prior else None,previous_facts=(prior or {}).get('fact_ids'))
        except Exception as e: fail(e)
        before=prior.get('coverage') if prior else None
        h.screened[req.job_id]=result; SessionPort(s).track(h.postings[req.job_id],coverage=result['coverage'])
        return {'before':before,'after':result['coverage'],'card':h.card(result),'run':h.view()}

@app.post('/api/session/{sid}/open-job')
def open_job(sid:str,req:Rescreen):
    s=get(sid); h=s['hunts'].get(req.run_id)
    if not h or req.job_id not in h.postings: raise HTTPException(404,'Unknown posting.')
    p=h.postings[req.job_id]
    if p.snippet or not p.text.strip(): raise HTTPException(409,'This is a snippet. Open the source and paste the complete JD.')
    with s['mutex']:
        try: requirements=match(s['model'],s['facts'],p.text)
        except Exception as e: fail(e)
        s.update(jd=p.text,job=p.brief(),requirements=requirements,bullets=[],history=[],pending_fact=None,revision=s['revision']+1,basis=s['basis']+1)
        SessionPort(s).track(p)
        return snapshot(s)

class PrepareOne(BaseModel):
    run_id:str
    job_id:str
    acknowledge_conflict:bool=False

@app.post('/api/session/{sid}/prepare')
def prepare_one(sid:str,req:PrepareOne):
    """Manually ask for a packet for a screened job (same generator/critic path the agent uses)."""
    s=get(sid); h=s['hunts'].get(req.run_id)
    if not h or req.job_id not in h.screened: raise HTTPException(404,'Screen this job first.')
    if not h.settled: raise HTTPException(409,'Wait for the hunt to finish.')
    # Refresh screening and evidence together. Never combine old scores with new facts.
    with s['mutex']:
        h.facts=list(s['facts'])
        try:
            h.screened[req.job_id]=h.screen_one(req.job_id)
            row=h.screened[req.job_id]
            if (row['eligibility']=='conflict' or row['incomplete']) and not req.acknowledge_conflict:
                raise HTTPException(409,'This posting has a constraint conflict or incomplete description. Review it and explicitly confirm before drafting.')
            if row['incomplete']: raise HTTPException(409,'Paste the full job description in the workbench before drafting.')
            result=h.t_prepare_application(req.job_id,manual=True)
            if result.get('error'): raise HTTPException(409,result['error'])
            return result
        except Exception as e: fail(e)

@app.post('/api/session/{sid}/watch')
def watch(sid:str):
    """Re-check the last hunt's boards and report postings not seen before. No LLM call."""
    s=get(sid)
    with s['mutex']: w=s['watch']
    if not w: raise HTTPException(409,'Run a hunt first so there is something to watch.')
    where=Where(**w['where']) if w.get('where') else from_text(w.get('location',''))
    if w.get('mode')=='market': found,report,total=search_market(BOARDS.get,w['keywords'],where,w.get('sectors',[]),limit=50)
    else: found,report,total=search(BOARDS,w['companies'],w['keywords'],where,limit=50)
    with s['mutex']:
        new=[p for p in found if p.id not in s['seen_jobs']]; s['seen_jobs'].update(p.id for p in found)
    item=SessionPort(s).add_inbox('new_jobs',jobs=[p.brief() for p in new[:10]],checked=len(found),boards=report) if new else None
    return {'new':len(new),'checked':len(found),'item':item}

class JobUrl(BaseModel):
    url:str=Field(min_length=10,max_length=500)

LINK_READS={}  # session id -> recent timestamps; a simple per-session limit on server-side page fetches
def _limit_links(sid,limit=12,window=600):
    now=time.time(); hits=[t for t in LINK_READS.get(sid,[]) if now-t<window]
    if len(hits)>=limit: raise HTTPException(429,'Too many links in a short time. Wait a few minutes, or paste the description.')
    LINK_READS[sid]=hits+[now]
@app.post('/api/session/{sid}/job-url')
def job_from_url(sid:str,req:JobUrl):
    s=get(sid); _limit_links(sid)
    try: p=fetch_url(BOARDS,req.url)
    except ValueError as e: raise HTTPException(422,str(e))
    except Exception as e: fail(e)
    with s['mutex']:
        try: requirements=match(s['model'],s['facts'],p.text)
        except Exception as e: fail(e)
        s.update(jd=p.text,job=p.brief(),requirements=requirements,bullets=[],history=[],pending_fact=None,revision=s['revision']+1,basis=s['basis']+1)
        SessionPort(s).track(p)
        return snapshot(s)

class Stage(BaseModel):
    stage:str

@app.post('/api/session/{sid}/tracker/{job_id:path}')
def set_stage(sid:str,job_id:str,req:Stage):
    s=get(sid)
    if req.stage not in STAGES: raise HTTPException(400,'Unknown stage.')
    with s['mutex']:
        row=s['tracker'].get(job_id)
        if not row: raise HTTPException(404,'Unknown job.')
        row['stage']=req.stage  # the candidate records what they did; the agent never applies
        return {'tracker':sorted(s['tracker'].values(),key=lambda r:-(r['coverage'] or 0))}


# ---------------------------------------------------------------------------
# Complete application documents: generate, review as a whole, edit, approve once, export.
from fastapi.responses import Response
from documents import build_resume, build_letter, recheck_edit, flagged, to_docx
DOC_KINDS={'resume','letter'}

class DocRequest(BaseModel):
    motivation:str=Field(default='',max_length=1000)
class DocEdit(BaseModel):
    text:str=Field(min_length=20,max_length=20000)
class DocApprove(BaseModel):
    acknowledge_flags:bool=False

def doc_for(s,kind):
    if kind not in DOC_KINDS: raise HTTPException(404,'Unknown document.')
    d=current_docs(s).get(kind)
    if not d: raise HTTPException(409,'Generate this document for the current job first.')
    return d

@app.post('/api/session/{sid}/documents/{kind}')
def make_document(sid:str,kind:str,req:DocRequest):
    s=get(sid)
    if kind not in DOC_KINDS: raise HTTPException(404,'Unknown document.')
    with s['mutex']:
        if not s['jd']: raise HTTPException(409,'Choose a job first.')
        try:
            if kind=='resume': d=build_resume(s['model'],s['facts'],s['resume'],s['jd'],s['requirements'],s.get('job'))
            else: d=build_letter(s['model'],s['facts'],s['resume'],s['jd'],s['requirements'],s.get('job'),req.motivation)
        except Exception as e: fail(e)
        d['basis']=s['basis']; s['docs'][kind]=d
        return d

@app.put('/api/session/{sid}/documents/{kind}')
def edit_document(sid:str,kind:str,req:DocEdit):
    s=get(sid)
    with s['mutex']:
        d=doc_for(s,kind)
        try: return recheck_edit(s['model'],d,req.text,s['facts'],s['resume'],s['jd'])
        except Exception as e: fail(e)

@app.post('/api/session/{sid}/documents/{kind}/approve')
def approve_document(sid:str,kind:str,req:DocApprove):
    s=get(sid)
    with s['mutex']:
        d=doc_for(s,kind); bad=flagged(d)
        if bad and not req.acknowledge_flags:
            raise HTTPException(409,f'{len(bad)} highlighted sentence(s) are not supported by your evidence. Fix or remove them, or confirm you take responsibility for them.')
        d['approved']=True; d['approved_with_flags']=len(bad)
        return d

@app.get('/api/session/{sid}/documents/{kind}/export')
def export_document(sid:str,kind:str,format:str='text'):
    s=get(sid)
    with s['mutex']:
        d=doc_for(s,kind)
        if not d['approved']: raise HTTPException(409,'Review and approve the document before exporting.')
        company=((d.get('job') or {}).get('company') or 'role').replace(' ','-')
        name=f"{'resume' if kind=='resume' else 'cover-letter'}-{company}"
        if format=='text': return {'text':d['text'],'filename':name+'.txt','verified':not d.get('approved_with_flags'),'unverified_sentences':d.get('approved_with_flags',0)}
        if format=='docx':
            return Response(to_docx(d),media_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                            headers={'Content-Disposition':f'attachment; filename="{name}.docx"'})
        raise HTTPException(400,'Format must be text or docx.')
