"""Shared evidence, explicit opportunity decisions and evidence-grounded preparation."""
from typing import Literal
from pydantic import BaseModel, Field
from schemas import Fact, Requirement, Audit
from agents import dump, match
from checks import skills, numbers, positive_skills
from eligibility import Preferences, assess, rank_key
from types import SimpleNamespace

class Job(BaseModel):
    title:str=Field(min_length=1,max_length=150)
    jd:str=Field(min_length=5,max_length=12000)
class Compare(BaseModel):
    jobs:list[Job]=Field(min_length=1,max_length=5)
    preferred_weight:float=Field(default=.5,ge=0,le=1)
    preferences:Preferences=Field(default_factory=Preferences)
class Claim(BaseModel):
    text:str
    sources:list[str]=Field(default_factory=list)
class Material(BaseModel):
    claims:list[Claim]
class MaterialRequest(BaseModel):
    kind:Literal['cover_letter','application_answer']
    question:str=Field(default='',max_length=2000)
    motivation:str=Field(default='',max_length=1000)
class InterviewQuestion(BaseModel):
    question:str
    requirement_id:str
    sources:list[str]=Field(default_factory=list)
    preparation_gap:str
class InterviewPlan(BaseModel):
    questions:list[InterviewQuestion]
class InterviewAnswer(BaseModel):
    index:int=Field(ge=0)
    answer:str=Field(min_length=3,max_length=4000)
class Feedback(BaseModel):
    strengths:list[str]
    gaps:list[str]
    follow_up:str
    consistency_note:str

def score(reqs, weight=.5):
    # Evidence coverage, not an interview probability. Eligibility stays separate.
    values={'supported':1,'partial':.5,'missing':0}
    required=[r for r in reqs if r.priority=='required']; preferred=[r for r in reqs if r.priority=='preferred']
    def coverage(rows): return sum(values[r.status] for r in rows)/len(rows) if rows else None
    a,b=coverage(required),coverage(preferred)
    # Required evidence dominates; preferred weight controls only the bonus.
    combined=(a+weight*b)/(1+weight) if a is not None and b is not None else (a if a is not None else b)
    return {'required_coverage':a,'preferred_coverage':b,'coverage':combined,'required_gaps':[r.text for r in required if r.status!='supported']}

def compare_jobs(model,facts,jobs,weight,preferences=None):
    out=[]
    for j in jobs:
        req=match(model,facts,j.jd)
        out.append({'title':j.title,'jd':j.jd,'requirements':dump(req),**score(req,weight),**assess(SimpleNamespace(title=j.title,text=j.jd,snippet=False),preferences or Preferences())})
    return sorted(out,key=rank_key,reverse=True)

def audit_claims(model,claims,facts):
    bank={f.id:f for f in facts}; errors=[]; valid=[]
    for i,c in enumerate(claims):
        e=[]
        if not c.text.strip() or not c.sources or any(k not in bank for k in c.sources): e.append('Missing text or valid evidence.')
        else:
            evidence='\n'.join(bank[k].quote for k in c.sources)
            if (skills(c.text)-skills(evidence)) or (positive_skills(c.text)-positive_skills(evidence)): e.append('Unsupported skill tokens.')
            if numbers(c.text)-numbers(evidence): e.append('Unsupported numbers.')
            # Motivation can express an interest, not a credential. The critic sees the label and exact quote.
            if all(bank[k].experience.startswith('Application motivation') for k in c.sources) and __import__('re').search(r'\b(?:built|led|developed|deployed|achieved|implemented|worked|used|managed|evaluated|designed|earned)\b',c.text,__import__('re').I): e.append('Motivation alone cannot support a past accomplishment.')
        errors.append(e)
        if not e: valid.append(i)
    if valid:
        verdicts=model.call('material_critic',Audit,'Audit each text against its cited exact quotes, in order. Reject any unsupported personal claim, ownership, outcome, scope or cross-experience attribution. Accept faithful paraphrase and standard broader terms the quotes directly support (a Tableau dashboard is data visualization); judge facts, not wording. A statement about the employer or role is supported only if the job description quote says it. Evidence labeled Application motivation is ONLY a user-stated interest or aspiration, never evidence of past accomplishments, skills or employer facts. Reject turning aspirations into experience. Return one verdict per input.',[{'bullet':claims[i].text,'evidence':[{'quote':bank[k].quote,'experience':bank[k].experience} for k in claims[i].sources]} for i in valid]).verdicts
        for pos,i in enumerate(valid):
            if len(verdicts)!=len(valid): errors[i]=['Critic count mismatch.']
            elif not verdicts[pos].supported or verdicts[pos].issues: errors[i]=verdicts[pos].issues or ['Unsupported claim.']
    return errors

def material(model,facts,jd,req):
    if req.kind=='application_answer' and not req.question.strip(): raise ValueError('Enter the application question first.')
    extra=[]
    if req.motivation.strip(): extra=[Fact(id='M1',quote=req.motivation.strip(),experience='Application motivation (user-stated intent only)',origin='user')]
    facts=[*facts,*extra]
    feedback=[]; history=[]; best=None
    for attempt in range(2):
        claims=model.call('material_generate',Material,'Write a concise application draft as individually auditable sentences, each with evidence IDs. Use relevant factual candidate statements and user-stated motivations if provided (M1). M1 is only evidence of interest or aspiration, not past skills or achievements. No unsupported company facts or invented personal motivations. Do not simply repeat the entire resume; choose evidence relevant to the actual question and connect it into a coherent draft. For cover letter produce a body, not greeting/signature. For application answer address question directly. At most six sentences. Revise using feedback.',{'facts':dump(facts),'jd':jd,'kind':req.kind,'question':req.question,'feedback':feedback}).claims[:6]
        errors=audit_claims(model,claims,facts)
        history.extend([{'round':attempt+1,'text':c.text,'issues':e} for c,e in zip(claims,errors)])
        # Keep the round with the most verified sentences: a revision that comes back empty or
        # worse must not throw away an earlier usable draft.
        if best is None or sum(not e for e in errors)>=sum(not e for e in best[1]): best=(claims,errors)
        if claims and not any(errors): break
        feedback=[{'text':c.text,'issues':e} for c,e in zip(claims,errors) if e]
    claims,errors=best
    return {'claims':[{'id':i,'text':c.text,'sources':c.sources,'status':'blocked' if e else 'pending','issues':e} for i,(c,e) in enumerate(zip(claims,errors))],'history':history,'context_evidence':dump(extra)}

def interview_plan(model,facts,requirements,jd):
    result=model.call('interview_plan',InterviewPlan,'Create up to five realistic interview questions tied to a requirement and existing evidence. Include a preparation gap, distinguish unknown experience from lack of skill, never invent candidate answers. Include technical and ownership questions.',{'facts':dump(facts),'requirements':dump(requirements),'jd':jd})
    ids={f.id for f in facts}; reqids={r.id for r in requirements}
    return [q.model_dump() for q in result.questions[:5] if q.requirement_id in reqids and all(i in ids for i in q.sources)]
