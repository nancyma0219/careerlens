"""Re-screening keeps the requirement list fixed and never lowers a requirement whose evidence still exists."""
from agents import rematch
from schemas import Fact, Requirement, Match
class Flaky:
    """Returns a *different* parse on purpose (renumbered, reordered, one dropped, one weaker)."""
    def __init__(self): self.trace=[]; self.seen=None
    def call(self,name,schema,instructions,data,**k):
        self.seen=data
        assert [r['id'] for r in data['requirements']]==['R1','R2','R3']  # frozen list was sent
        return Match(requirements=[Requirement(id='a',text='SQL',priority='required',status='partial',sources=['F2']),
                                   Requirement(id='b',text='Python',priority='required',status='supported',sources=['F1'])])
def test_frozen_requirements_and_monotonic_floor():
    facts=[Fact(id='F1',quote='Used Python.',experience='A',origin='resume'),Fact(id='F2',quote='Wrote SQL queries.',experience='A',origin='resume'),
           Fact(id='F3',quote='Built dashboards.',experience='A',origin='user')]
    prev=[Requirement(id='R1',text='Python',priority='required',status='supported',sources=['F1']),
          Requirement(id='R2',text='SQL',priority='required',status='supported',sources=['F2']),
          Requirement(id='R3',text='Dashboards',priority='preferred',status='missing')]
    out=rematch(Flaky(),facts,'jd',prev)
    assert [(r.id,r.text,r.priority) for r in out]==[(p.id,p.text,p.priority) for p in prev]  # same list, same order
    assert [r.status for r in out]==['supported','supported','missing']  # SQL not lowered: F2 still exists


def test_unchanged_rewrite_needs_no_approval_and_reason_is_kept():
    from agents import run_verified
    from schemas import Draft, Bullet, Audit, Verdict
    class M:
        trace=[]
        def call(self,name,schema,instructions,data,**k):
            if name=='generate':
                assert data['requirements'][0]['text']=='Python'  # matched requirements reach the generator
                return Draft(bullets=[Bullet(original_id='F1',text='Used Python.',sources=['F1'],reason='Already aligned'),
                                      Bullet(original_id='F2',text='Wrote SQL queries for reporting.',sources=['F2'],reason='Targets SQL')])
            return Audit(verdicts=[Verdict(supported=True) for _ in data])
    facts=[Fact(id='F1',quote='Used Python.',experience='A',origin='resume'),Fact(id='F2',quote='Wrote SQL queries.',experience='A',origin='resume')]
    out,_=run_verified(M(),facts,'jd',[Requirement(id='R1',text='Python',priority='required',status='supported',sources=['F1'])])
    assert [(b['status'],b['reason']) for b in out]==[('fallback','Already aligned'),('pending','Targets SQL')]
