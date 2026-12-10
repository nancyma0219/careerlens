"""Deterministic guardrail, failure-mode and API regressions for v0.4."""
import sys,time,json,threading
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from fastapi.testclient import TestClient
from hunter import Hunt,HuntRequest,MAX_SCREEN
from jobs import Posting,Boards,matches,parse_job_url,search_market,search
from eligibility import Preferences,assess,rank_key
from fixtures import load_market,make_get
from hunt_double import HuntModel,sample_facts,scripted_model
from schemas import Fact,Requirement,Match
import app as web
from agents import match
from career import score

class Port:
    def __init__(self):self.inbox=[];self.packets=[];self.finished=False
    def add_inbox(self,kind,**data):self.inbox.append({'kind':kind,**data});return data
    def add_packet(self,*args):self.packets.append(args)
    def finish_hunt(self,hunt):self.finished=True

def hunt_for(name='market_a',model=None,get=None):
    market=load_market(name); p=Port(); model=model or scripted_model(market)
    return Hunt(model,sample_facts(),HuntRequest(**market['request']),Boards(get or make_get(market)),p),market,p

def post(title='Data Analyst',text='Required: Python.',location='New York, NY',snippet=False):return Posting(id='p',source='pasted',board='sample',company='Sample',title=title,text=text,location=location,snippet=snippet)

@pytest.mark.parametrize('title,jd,expected',[('Senior Data Analyst','Required: Python.','conflict'),('Data Analyst','Minimum 5 years of professional experience required.','conflict'),('Data Analyst','Preferred qualifications\n5 years of experience','review'),('Data Analyst','We cannot provide visa sponsorship.','conflict'),('Data Analyst','Required: Python.','review')])
def test_explicit_constraints(title,jd,expected):
    p=Preferences(stage='early_career',years=0,sponsorship='needed');assert assess(post(title,jd),p)['eligibility']==expected

def test_unknown_not_disqualified_and_equivalence_review():
    assert assess(post(text='Required: 5 years of experience or equivalent experience.'),Preferences(years=0))['eligibility']=='review'
    assert assess(post(text='Minimum 5 years of professional experience.'),Preferences())['eligibility']=='review'
    assert assess(post(text='Visa sponsorship is not mentioned.'),Preferences())['eligibility']=='no_known_conflict'

def test_location_and_url_boundaries():
    assert not matches(post(location='New Yorkshire'),[],'New York')
    assert not matches(post(location='Buffalo, NY'),[],'New York, NY')
    assert matches(post(location='Queens, NY'),[],'New York')
    assert matches(post(location='Boston, MA'),[],'New York; Boston, MA')
    assert not parse_job_url('https://evil.example/boards.greenhouse.io/acme/jobs/123')
    assert not parse_job_url('https://boards.greenhouse.io.evil.example/acme/jobs/123')
    assert parse_job_url('https://job-boards.greenhouse.io/acme/jobs/123?gh_src=a')==('greenhouse','acme','123')
    assert parse_job_url('https://boards.greenhouse.io/embed/job_app?for=acme&token=123')==('greenhouse','acme','123')

def test_company_and_location_cannot_be_relaxed():
    h,m,_=hunt_for(); x=h.t_search_jobs(['outsider'],[], 'San Francisco')
    assert {b['company'] for b in x['boards']}==set(m['request']['companies'])  # the model cannot swap in other employers
    assert 'already run' in h.t_search_jobs(['northwind'],[], 'Boston')['error']    # identical search is not repeated
    assert h.search_calls==1
    assert not set(m['labels']['must_exclude'])&set(h.postings)
    assert h.search_params['where']['value']=='New York'  # the model's 'San Francisco' was ignored

def test_conflict_non_top_and_snippet_draft_denied():
    h,m,p=hunt_for('market_b');h.t_search_jobs(['northwind'],['analytics'],'')
    ids=m['labels']['acceptable_packets']+m['labels']['conflicts'];h.t_screen_jobs(ids)
    best=m['labels']['best']; alt=next(i for i in m['labels']['acceptable_packets'] if i!=best)
    assert h.view()['ranked'][0]['id']==best
    assert 'error' in h.t_prepare_application(m['labels']['conflicts'][0])
    assert 'error' in h.t_prepare_application(alt)
    h.screened[best]['incomplete']=True;assert 'error' in h.t_prepare_application(best)
    h.screened[best]['incomplete']=False
    assert h.t_prepare_application(best)['packet_ready']; assert len(p.packets)==1
    assert 'error' in h.t_prepare_application(best)

def test_retrieval_reranks_before_limit():
    market=load_market(); data=market['boards']['greenhouse/northwind']['jobs']; template=data[0]
    data.extend([{**template,'id':i,'title':'Senior Data Analyst','updated_at':'2026-12-08','content':'Required: Python and SQL.'} for i in range(10000,10035)])
    h,m,_=hunt_for(get=make_get(market));h.t_search_jobs(['northwind'],['data analyst'],'')
    assert m['labels']['best'] in h.postings

def test_trajectory_complete_and_no_silent_success():
    h,_,p=hunt_for();h.run();assert h.status=='done' and h.settled and p.finished
    h,_,p=hunt_for(model=HuntModel([('finish',{'summary':'I did everything!'})]));h.run();assert h.status=='failed' and p.finished
    m=load_market();h,_,p=hunt_for(model=HuntModel([('search_jobs',{'companies':m['request']['companies'],'location':''}),('finish',{'summary':'done'})]));h.run();assert h.status=='partial' and not p.packets
    h,_,_=hunt_for(model=HuntModel(),get=lambda url:(503,None));h.run();assert h.status=='failed'
    h,_,_=hunt_for();h.cancel.set();h.run();assert h.status=='cancelled' and not h.model.called

def test_no_matches_is_distinct_from_api_failure():
    m=load_market(); req=HuntRequest(**m['request']).model_copy(update={'location':'Tokyo'})
    script=[('search_jobs',{'companies':req.companies,'location':''}),('finish',{'summary':'done'})]
    h=Hunt(HuntModel(script),sample_facts(),req,Boards(make_get(m)),Port());h.run();assert h.status=='no_matches'
    h=Hunt(HuntModel(script),sample_facts(),req,Boards(lambda url:(503,None)),Port());h.run();assert h.status=='failed'

def test_screen_budget_counts_failed_attempts():
    class Broken(HuntModel):
        def call(self,*args,**kwargs):raise RuntimeError('bad model')
    h,_,_=hunt_for(model=Broken()); h.postings={str(i):post() for i in range(12)}
    assert len(h.t_screen_jobs(list(h.postings))['errors'])==MAX_SCREEN
    assert len(h.attempted_screen)==MAX_SCREEN and not h.screened
    assert 'error' in h.t_screen_jobs(['10','11'])

def test_cancel_prevents_queued_provider_calls():
    called=[]; stopped=threading.Event()
    def get(url):called.append(url);stopped.set();return 503,None
    result=Boards(get).fetch('example',stopped.is_set)
    assert len(called)==1 and 'stopped' in result.error.lower()

@pytest.fixture
def api(monkeypatch):
    market=load_market(); monkeypatch.setattr(web,'Model',lambda:scripted_model(market)); web.sessions.clear()
    yield TestClient(web.app)
    for s in list(web.sessions.values()):web.cancel_session(s)
    web.sessions.clear()

def start_api(api):
    s=api.get('/sample').json(); r=api.post('/api/session',json={'resume':s['resume'],'supplement':s['supplement']});assert r.status_code==200,r.text
    return '/api/session/'+r.json()['session_id']

def test_background_inbox_open_approve_and_passport(api):
    p=start_api(api);r=api.post(p+'/hunt',json={**load_market()['request'],'demo_market':True});assert r.status_code==200,r.text;rid=r.json()['id']
    for _ in range(100):
        v=api.get(p+'/hunt/'+rid).json()
        if v['settled']:break
        time.sleep(.02)
    assert v['status']=='done' and v['settled']; assert all(c['fictional'] and not c['url'] for c in v['ranked'])
    b=api.get(p+'/inbox').json(); packet=next(i for i in b['items'] if i['kind']=='packet');assert packet['job']['fictional']
    r=api.post(p+'/packets/'+packet['packet_id']+'/open');assert r.status_code==200,r.text;s=r.json()
    assert api.get(p+'/export').status_code==409
    for bullet in s['bullets']:
        s=api.post(p+'/review',json={'original_id':bullet['original_id'],'action':'approve','revision':s['revision']}).json()
    assert api.get(p+'/export').status_code==200
    passport=api.get(p+'/passport').json();assert passport['format']=='careerlens-passport-v1' and 'approval' not in passport and 'session_id' not in passport
    assert api.get(p).headers['cache-control']=='no-store'
    assert api.delete(p).status_code==200 and api.get(p).status_code==404

def test_manual_open_and_prepare_rechecks_evidence(api):
    p=start_api(api);r=api.post(p+'/hunt',json={**load_market()['request'],'demo_market':True});rid=r.json()['id']
    for _ in range(100):
        v=api.get(p+'/hunt/'+rid).json()
        if v['settled']:break
        time.sleep(.02)
    conflict=next(c for c in v['ranked'] if c['eligibility']=='conflict')
    assert api.post(p+'/prepare',json={'run_id':rid,'job_id':conflict['id']}).status_code==409
    assert api.post(p+'/open-job',json={'run_id':rid,'job_id':v['ranked'][0]['id']}).status_code==200

def test_match_unrelated_citation_cannot_fully_support_known_skill():
    class Bad(HuntModel):
        def call(self,*args,**kw):return Match(requirements=[Requirement(id='r',text='Kubernetes',priority='required',status='supported',sources=['F1'])])
    assert match(Bad(),sample_facts(),'Required: Kubernetes.')[0].status!='supported'

def test_negated_skill_not_evidence():
    from checks import positive_skills,check
    from schemas import Bullet
    f=Fact(id='F1',quote='I used Temporal. I did not design infrastructure or use Kubernetes.',experience='A',origin='resume')
    assert 'Temporal' in positive_skills(f.quote) and 'Kubernetes' not in positive_skills(f.quote)
    assert check(Bullet(original_id='F1',text='Used Kubernetes.',sources=['F1']),[f])
    assert not check(Bullet(original_id='F1',text='Used Temporal.',sources=['F1']),[f])

def test_material_edit_resets_approval_and_blocks_invalid_claim(api):
    p=start_api(api);assert api.post(p+'/job',json={'jd':'Required Python and SQL.'}).status_code==200
    a=api.post(p+'/material',json={'kind':'cover_letter','motivation':'I want to learn more about data engineering.'}).json();assert a['context_evidence'][0]['id']=='M1'
    id=a['id'];assert api.post(p+'/material/review',json={'artifact_id':id,'claim_id':0,'approve':True}).status_code==200
    assert api.get(p+'/material/'+id+'/export').status_code==200
    a=api.post(p+'/material/edit',json={'artifact_id':id,'claim_id':0,'text':'Deployed Kubernetes.','sources':['F1']}).json();assert a['claims'][0]['status']=='blocked'
    assert api.get(p+'/material/'+id+'/export').status_code==409
    assert api.post(p+'/material/review',json={'artifact_id':id,'claim_id':0,'approve':True}).status_code==400
    assert 'M1' not in {f['id'] for f in api.get(p).json()['facts']}

def test_motivation_does_not_authorize_past_achievement():
    from career import Claim,audit_claims
    f=Fact(id='M1',quote='I want to learn Kubernetes.',experience='Application motivation (user-stated intent only)',origin='user')
    assert audit_claims(HuntModel(),[Claim(text='Deployed Kubernetes.',sources=['M1'])],[f])[0]
