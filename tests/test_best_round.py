from types import SimpleNamespace as NS
from career import material, MaterialRequest, Material, Claim
from schemas import Fact, Audit, Verdict
class M:
    def __init__(self): self.n=0
    def call(self,name,schema,instructions,data,**k):
        if name=='material_generate':
            self.n+=1
            return Material(claims=[Claim(text='Used Python for OCR processing.',sources=['F1']),Claim(text='Led a Kubernetes team.',sources=['F1'])] if self.n==1 else [])
        return Audit(verdicts=[Verdict(supported=True) for _ in data])
def test_empty_revision_keeps_earlier_usable_draft():
    f=[Fact(id='F1',quote='Used Python for OCR processing.',experience='A',origin='resume')]
    out=material(M(),f,'Python',MaterialRequest(kind='cover_letter'))
    assert [c['status'] for c in out['claims']]==['pending','blocked']
