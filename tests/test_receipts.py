import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from fastapi.testclient import TestClient
import app as web
from schemas import *
from agents import run_verified
from checks import check

RESUME='Maya Chen\nExperience: Internship\n- Assisted with Python OCR processing.\n- Evaluated 200 documents.\nEducation: MS Data Science'
class FakeModel:
    """Deterministic test double, never represented as live model performance."""
    def __init__(self): self.trace=[]; self.generated=0
    def call(self,name,schema,instructions,data):
        if name=='extract_resume': return Extraction(facts=[FactDraft(quote='Assisted with Python OCR processing.',experience='Internship'),FactDraft(quote='Evaluated 200 documents.',experience='Internship'),FactDraft(quote='Invented quote',experience='Internship')])
        if name=='match': return Match(requirements=[Requirement(id='x',text='Temporal',priority='required',status='supported' if len(data['facts'])>2 else 'partial',sources=['F3'] if len(data['facts'])>2 else ['F1'],question='What orchestration tools did you personally use?')])
        if name=='generate':
            self.generated+=1
            return Draft(bullets=[Bullet(original_id=i,text=('Led Kubernetes processing.' if self.generated==1 else 'Contributed to OCR processing using Python.') if i=='F1' else 'Evaluated 200 documents.',sources=[i]) for i in data['targets']])
        if name=='critic': return Audit(verdicts=[Verdict(supported=not ('Led' in row['bullet']),issues=['Ownership inflation'] if 'Led' in row['bullet'] else []) for row in data])
        raise AssertionError(name)

@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(web,'Model',FakeModel); web.sessions.clear(); return TestClient(web.app)

def setup(client):
    r=client.post('/api/session',json={'resume':RESUME,'jd':'Required: Temporal and Python'}); assert r.status_code==200,r.text
    return r.json()
def test_full_workflow(client):
    s=setup(client); assert len(s['facts'])==2; path='/api/session/'+s['session_id']
    r=client.post(path+'/discover',json={'requirement_id':'R1','experience':'Internship','answer':'Used Temporal for document processing.'}); assert len(r.json()['facts'])==2
    r=client.post(path+'/confirm-fact'); assert len(r.json()['facts'])==3; assert r.json()['requirements'][0]['status']=='supported'
    s=client.post(path+'/generate').json(); assert any(x['issues'] for x in s['history']); assert len(s['bullets'])==2
    assert client.get(path+'/export').status_code==409
    rev=s['revision']; s=client.post(path+'/review',json={'original_id':'F1','action':'approve','revision':rev}).json()
    assert client.post(path+'/review',json={'original_id':'F2','action':'reject','revision':rev}).status_code==409
    s=client.post(path+'/review',json={'original_id':'F2','action':'reject','revision':s['revision']}).json()
    out=client.get(path+'/export').json(); assert 'Contributed to OCR processing using Python.' in out['resume']; assert 'Evaluated 200 documents.' in out['resume']; assert 'Education: MS Data Science' in out['resume']; assert 'Kubernetes' not in out['resume']
    s=client.post(path+'/review',json={'original_id':'F1','action':'edit','text':'Led Python OCR processing.','sources':['F1'],'revision':s['revision']}).json(); assert s['edit_errors']; assert 'Assisted with Python OCR processing.' in client.get(path+'/export').json()['resume']
    assert client.delete(path).status_code==200; assert client.get(path).status_code==404

def test_session_isolation(client):
    a=setup(client); b=setup(client); assert a['session_id']!=b['session_id']; assert client.get('/api/session/invalid').status_code==404

def test_checks():
    f=[Fact(id='F1',quote='Assisted with Python OCR on 200 documents.',experience='A',origin='resume'),Fact(id='F2',quote='Used Kubernetes.',experience='B',origin='resume')]
    assert not check(Bullet(original_id='F1',text='Contributed to Python OCR on 200 documents.',sources=['F1']),f)
    for text,ids in [('Used Kubernetes.',['F1']),('Improved OCR by 200%.',['F1']),('Used K8s.',['F1','F2']),('Used Python.',['unknown']),('Used Python.',['F2'])]: assert check(Bullet(original_id='F1',text=text,sources=ids),f)

def test_fallback():
    class Bad(FakeModel):
        def call(self,name,schema,instructions,data):
            if name=='generate': return Draft(bullets=[Bullet(original_id='F1',text='Used Kubernetes.',sources=['F1'])])
            return super().call(name,schema,instructions,data)
    f=[Fact(id='F1',quote='Used Python.',experience='A',origin='resume')]
    b,h=run_verified(Bad(),f,'Kubernetes'); assert b[0]['status']=='fallback'; assert b[0]['text']=='Used Python.'; assert len(h)==2

def test_new_job_invalidates_approval(client):
    s=setup(client); path='/api/session/'+s['session_id']; s=client.post(path+'/generate').json(); s=client.post(path+'/job',json={'jd':'Python and SQL'}).json(); assert not s['bullets']; assert client.get(path+'/export').status_code==409
