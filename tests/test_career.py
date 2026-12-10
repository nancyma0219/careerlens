from test_receipts import FakeModel, client, setup
import app as web
from career import *
from schemas import Audit, Verdict

class CareerModel(FakeModel):
    def call(self,name,schema,instructions,data):
        if name=='material_generate': return Material(claims=[Claim(text='Used Python for OCR processing.',sources=['F1']),Claim(text='Used Kubernetes.',sources=['F1'])])
        if name=='material_critic': return Audit(verdicts=[Verdict(supported=True) for _ in data])
        if name=='interview_plan': return InterviewPlan(questions=[InterviewQuestion(question='Describe your OCR contribution.',requirement_id='R1',sources=['F1'],preparation_gap='Clarify ownership')])
        if name=='interview_feedback': return Feedback(strengths=['Specific'],gaps=['Explain design'],follow_up='What failed?',consistency_note='No contradiction identified')
        return super().call(name,schema,instructions,data)

def test_career_workflow(client,monkeypatch):
    monkeypatch.setattr(web,'Model',CareerModel); s=setup(client); p='/api/session/'+s['session_id']
    r=client.post(p+'/compare',json={'jobs':[{'title':'A','jd':'Python required'},{'title':'B','jd':'Temporal required'}]}); assert r.status_code==200; assert len(r.json()['jobs'])==2
    r=client.post(p+'/material',json={'kind':'cover_letter'}); assert r.status_code==200,r.text; a=r.json(); assert [c['status'] for c in a['claims']]==['pending','blocked']
    export=p+'/material/'+a['id']+'/export'; assert client.get(export).status_code==409
    assert client.post(p+'/material/review',json={'artifact_id':a['id'],'claim_id':1,'approve':True}).status_code==400
    assert client.post(p+'/material/review',json={'artifact_id':a['id'],'claim_id':0,'approve':True}).status_code==200
    assert client.get(export).json()['text']=='Used Python for OCR processing.'
    assert client.post(p+'/interview').status_code==200
    assert client.post(p+'/interview/answer',json={'index':0,'answer':'I contributed to Python OCR.'}).status_code==200
    assert client.post(p+'/job',json={'jd':'Another Python role'}).status_code==200
    assert client.get(export).status_code==409
    assert client.post(p+'/interview/answer',json={'index':0,'answer':'I contributed to Python OCR.'}).status_code==409

def test_score():
    from schemas import Requirement
    rows=[Requirement(id='R1',text='Python',priority='required',status='supported'),Requirement(id='R2',text='SQL',priority='required',status='partial'),Requirement(id='R3',text='Spark',priority='preferred',status='missing')]
    x=score(rows); assert x['required_coverage']==.75 and x['coverage']==.5 and x['required_gaps']==['SQL']
