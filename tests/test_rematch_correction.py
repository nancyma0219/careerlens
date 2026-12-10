from agents import rematch
from schemas import Fact, Match, Requirement

X = 'Document AI Intern — Contoso'
F1 = Fact(id='F1', quote='Worked on a Kubernetes deployment project.', experience=X, origin='resume', skills=['Kubernetes'])
F2 = Fact(id='F2', quote='My responsibility was only data analysis. I did not personally use Kubernetes.', experience=X, origin='user')
PREV = [Requirement(id='R1', text='Kubernetes experience', priority='required', status='supported', sources=['F1'])]

class Judge:
    trace = []
    def __init__(self, status, sources): self.status, self.sources = status, sources
    def call(self, name, schema, instructions, data, **k):
        return Match(requirements=[Requirement(id='R1', text='Kubernetes experience', priority='required', status=self.status, sources=self.sources)])

def test_correction_from_same_experience_can_lower_status():
    out = rematch(Judge('partial', ['F1', 'F2']), [F1, F2], 'Required: Kubernetes', PREV, new_ids=['F2'])
    assert out[0].status == 'partial' and 'Lowered from supported to partial' in out[0].change and 'F2' in out[0].sources

def test_rejudging_noise_without_new_evidence_does_not_lower_status():
    out = rematch(Judge('partial', ['F1']), [F1], 'Required: Kubernetes', PREV, new_ids=[])
    assert out[0].status == 'supported' and out[0].change == ''
