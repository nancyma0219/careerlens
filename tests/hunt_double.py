"""Model double for reproducible harness tests, never a live result."""
from types import SimpleNamespace as NS
import json,re
from schemas import Fact, Extraction, FactDraft, Requirement, Match, Bullet,Draft,Audit,Verdict
from career import Material,Claim
from fixtures import load_market

def sample_facts():
    # Quotes copied verbatim from samples/demo.json so the double passes the exact-quote check.
    return [Fact(id='F1',quote='Contributed to a Python OCR pipeline that processed scanned contracts for 4 enterprise clients.',experience='Document AI Intern — Contoso Translations, Remote (Jan 2025 – May 2025)',origin='resume',skills=['Python','OCR']),
            Fact(id='F2',quote='Evaluated translation quality on 200 documents using SQL and Python, and wrote the error-category report shared with the ML team.',experience='Document AI Intern — Contoso Translations, Remote (Jan 2025 – May 2025)',origin='resume',skills=['SQL','Python']),
            Fact(id='F3',quote='Built a dashboard in Tableau to summarize 3,400 survey responses for the graduate affairs office.',experience='Graduate Survey Insights — research assistant, Columbia Data Science Institute (Spring 2025)',section='Projects',origin='resume',skills=['Tableau']),
            Fact(id='F4',quote='Columbia University — M.S. in Data Science, expected May 2027',experience='Columbia University — M.S. in Data Science, expected May 2027',section='Education',origin='resume')]

class HuntModel:
    def __init__(self,script=()):self.trace=[];self.script=list(script); self.called=[]
    def chat(self,name,messages,tools):
        self.called.append(name)
        if not self.script:return NS(content='',tool_calls=[])
        n,a=self.script.pop(0); return NS(content='',tool_calls=[NS(id=name,function=NS(name=n,arguments=json.dumps(a)))])
    def call(self,name,schema,instructions,data,**kw):
        self.called.append(name)
        if name=='extract_resume': return Extraction(facts=[FactDraft(quote=f.quote,experience=f.experience,skills=f.skills,section=f.section) for f in sample_facts()])
        if name=='extract_supplement': return Extraction(facts=[])
        if name=='match':
            jd=data['jd']; rows=[]
            for skill,src in [('Python','F1'),('SQL','F2'),('data visualization','F3'),('Tableau','F3'),('workflow orchestration',None),('Kubernetes',None),('Terraform',None),('Kafka',None),('AWS',None)]:
                if re.search(r'\b'+re.escape(skill)+r'\b',jd,re.I): rows.append(Requirement(id='x',text=skill,priority='preferred' if skill=='Tableau' and 'Preferred: Tableau' in jd else 'required',status='supported' if src else 'missing',sources=[src] if src else [],question='' if src else 'What direct experience, if any, do you have?'))
            return Match(requirements=rows)
        if name=='generate':return Draft(bullets=[Bullet(original_id=i,text=next(f['quote'] for f in data['facts'] if f['id']==i).rstrip('.')+', tailored for the role.',sources=[i],reason='Targets a matched requirement.') for i in data['targets']])
        if name=='material_generate':return Material(claims=[Claim(text='I contributed to a Python OCR pipeline that processed scanned contracts.',sources=['F1'])])
        if name=='resume_summary':
            from documents import SummaryDraft, Sent
            return SummaryDraft(sentences=[Sent(text='Data science student who built a Python OCR pipeline, seeking an analytics role.',sources=['F1'])])
        if name=='letter_generate':
            from documents import LetterDraft, Para, Sent
            return LetterDraft(greeting='Dear Hiring Team,',closing='Sincerely,\nAlex Rivera',paragraphs=[
                Para(sentences=[Sent(text='I am writing to apply for this role.',kind='transition')]),
                Para(sentences=[Sent(text='I contributed to a Python OCR pipeline that processed scanned contracts.',sources=['F1'])]),
                Para(sentences=[Sent(text='Thank you for considering my application.',kind='transition')])])
        if name in ('critic','material_critic','transition_critic'):return Audit(verdicts=[Verdict(supported=True) for _ in data])
        if name=='job_critic':return Audit(verdicts=[Verdict(supported=True) for _ in data['sentences']])
        raise AssertionError(name)

def scripted_model(market):
    req=market['request']; labels=market['labels']; best=labels['best']; ids=list(dict.fromkeys(labels['acceptable_packets']+labels['conflicts']))
    return HuntModel([('search_jobs',{'companies':req['companies'],'title_keywords':req['keywords'],'location':req['location']}),('screen_jobs',{'job_ids':ids}),('prepare_application',{'job_id':best}),('finish',{'summary':'reference'})])
