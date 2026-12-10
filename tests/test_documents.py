import re
"""Complete resume and cover letter: generated whole, checked per sentence, edited, approved once, exported."""
import json
import pytest
from fastapi.testclient import TestClient
from schemas import Fact, Requirement, Draft, Bullet, Audit, Verdict, Extraction, FactDraft, Match
from documents import check_sentences, build_resume, build_letter, recheck_edit, flagged, SummaryDraft, LetterDraft, Para, Sent, blocks, candidate_name
import app as web

RESUME = """ALEX RIVERA
New York, NY · alex@example.com

EXPERIENCE
Data Analyst Intern — Northwind Health (Jun 2025 – Aug 2025)
- Built SQL queries and a Tableau dashboard tracking no-show rates across 12 clinics.
- Ran an A/B test of SMS reminders that reduced no-shows by 6%.
Document AI Intern — Contoso (Jan 2025 – May 2025)
- Contributed to a Python OCR pipeline for scanned contracts.

EDUCATION
Columbia University — M.S. in Data Science, expected May 2027

SKILLS
Python (pandas), SQL, Tableau, Excel"""
NW = 'Data Analyst Intern — Northwind Health (Jun 2025 – Aug 2025)'; CT = 'Document AI Intern — Contoso (Jan 2025 – May 2025)'
FACTS = [Fact(id='F1', quote='Built SQL queries and a Tableau dashboard tracking no-show rates across 12 clinics.', experience=NW, origin='resume', skills=['SQL', 'Tableau']),
         Fact(id='F2', quote='Ran an A/B test of SMS reminders that reduced no-shows by 6%.', experience=NW, origin='resume'),
         Fact(id='F3', quote='Contributed to a Python OCR pipeline for scanned contracts.', experience=CT, origin='resume', skills=['Python', 'OCR']),
         Fact(id='F4', quote='Columbia University — M.S. in Data Science, expected May 2027', experience='Columbia University — M.S. in Data Science, expected May 2027', section='Education', origin='resume'),
         Fact(id='F5', quote='Python (pandas), SQL, Tableau, Excel', experience='Skills', section='Skills', origin='resume')]
REQS = [Requirement(id='R1', text='A/B testing', priority='required', status='supported', sources=['F2']),
        Requirement(id='R2', text='SQL', priority='required', status='supported', sources=['F1']),
        Requirement(id='R3', text='Kubernetes', priority='preferred', status='missing'),
        Requirement(id='R4', text='Experimentation with stakeholders', priority='required', status='partial', sources=['F2'])]
JD = 'Data Analyst at Acme. Required: A/B testing, SQL, Tableau. Preferred: Kubernetes. Acme serves 2 million riders.'


class DocModel:
    """Scripted model: first summary/letter round contains a fabrication, the revision fixes it."""
    def __init__(self, letter_rounds=None):
        self.trace = []; self.calls = []; self.letter_rounds = letter_rounds
    def call(self, name, schema, instructions, data, **k):
        self.calls.append(name)
        if name == 'generate':
            return Draft(bullets=[Bullet(original_id=i, text={'F2': 'Designed and ran an A/B test of SMS reminders that reduced no-shows by 6%.'}.get(i, next(f['quote'] for f in data['facts'] if f['id'] == i)),
                                         sources=[i], reason='Targets A/B testing' if i == 'F2' else 'Already aligned') for i in data['targets']])
        if name == 'resume_summary':
            bad = not data['feedback']
            return SummaryDraft(sentences=[Sent(text='Data science student with Kubernetes experience.' if bad else 'Data science M.S. student who ran A/B tests and built SQL dashboards.', sources=['F4', 'F2', 'F1'])])
        if name == 'letter_generate':
            if self.letter_rounds is not None: return self.letter_rounds.pop(0)
            first = not data['feedback']
            return LetterDraft(greeting='Dear Hiring Team at Acme,', closing='Sincerely,\nAlex Rivera', paragraphs=[
                Para(sentences=[Sent(text='I am excited to apply for the Data Analyst role at Acme.', kind='transition'),
                                Sent(text='Acme serves 2 million riders.', kind='job', sources=['JD']),
                                Sent(text='I have always loved transit.', kind='motivation', sources=['M1'])]),
                Para(sentences=[Sent(text='At Northwind Health I ran an A/B test that reduced no-shows by 6%.', sources=['F2']),
                                Sent(text='I also deployed services on Kubernetes.' if first else 'I also built SQL queries and a Tableau dashboard across 12 clinics.', sources=['F1'])]),
                Para(sentences=[Sent(text='Thank you for your consideration.', kind='transition')])])
        if name in ('critic', 'material_critic'):
            bad = lambda b: 'Kubernetes' in b or 'Mentored' in b
            return Audit(verdicts=[Verdict(supported=not bad(row['bullet']), issues=['Unsupported'] if bad(row['bullet']) else []) for row in data])
        if name == 'job_critic':
            return Audit(verdicts=[Verdict(supported=('2 million' in s and '2 million' in data['job_description']) or 'role' in s.lower()) for s in data['sentences']])
        if name == 'transition_critic':
            bad = lambda s: re.search(r'leadership|expert', s, re.I)
            return Audit(verdicts=[Verdict(supported=not bad(row['sentence']), issues=['Unsupported leadership claim'] if bad(row['sentence']) else []) for row in data])
        if name == 'extract_resume':
            return Extraction(facts=[FactDraft(quote=f.quote, experience=f.experience, section=f.section) for f in FACTS])
        if name == 'match':
            return Match(requirements=[Requirement(id='x', text=r.text, priority=r.priority, status=r.status, sources=r.sources) for r in REQS])
        raise AssertionError(name)


def test_resume_is_complete_ordered_and_checked():
    d = build_resume(DocModel(), FACTS, RESUME, JD, REQS, {'company': 'Acme', 'title': 'Data Analyst'})
    assert d['header'] == ['ALEX RIVERA', 'New York, NY · alex@example.com']
    nw = d['entries'][0]
    assert nw['heading'] == NW and nw['bullets'][0]['fact_id'] == 'F2'   # most relevant bullet first
    assert nw['bullets'][0]['changed'] and nw['bullets'][0]['reason'] == 'Targets A/B testing'
    assert d['summary'][0]['text'].startswith('Data science M.S.') and not d['summary'][0]['issues']  # fabricated round replaced
    names = [s['name'] for s in d['skills']]
    assert names[:2] == ['SQL', 'Tableau'] and 'Kubernetes' not in names and 'pandas' in names  # JD-relevant first, nothing invented
    t = d['text']
    assert t.index('SUMMARY') < t.index('SKILLS') < t.index('EXPERIENCE') < t.index('EDUCATION') and 'M.S. in Data Science' in t
    assert not flagged(d)


def test_letter_is_whole_and_flags_what_it_cannot_support():
    d = build_letter(DocModel(), FACTS, RESUME, JD, REQS, {'company': 'Acme'})
    text = d['text']
    assert text.startswith('Dear Hiring Team at Acme,') and text.rstrip().endswith('Alex Rivera') and text.count('\n\n') >= 3
    issues = {u['text']: u['issues'] for u in d['units']}
    assert issues['Acme serves 2 million riders.'] == []                    # employer fact from the posting
    assert issues['I have always loved transit.']                            # no motivation was given: flagged, not hidden
    assert not any('Kubernetes' in u['text'] for u in d['units'])            # fabricated sentence revised away
    d2 = build_letter(DocModel(), FACTS, RESUME, JD, REQS, {'company': 'Acme'}, motivation='I have always loved transit.')
    assert not next(u for u in d2['units'] if u['kind'] == 'motivation')['issues']


def test_transition_cannot_smuggle_skills_and_empty_revision_keeps_draft():
    first = LetterDraft(greeting='Dear Hiring Manager,', closing='Sincerely,', paragraphs=[Para(sentences=[
        Sent(text='I am a Kubernetes expert.', kind='transition'), Sent(text='I contributed to a Python OCR pipeline for scanned contracts.', sources=['F3'])])])
    d = build_letter(DocModel(letter_rounds=[first, LetterDraft(greeting='x', closing='y', paragraphs=[])]), FACTS, RESUME, JD, REQS)
    assert d['greeting'] == 'Dear Hiring Manager,' and flagged(d)[0]['text'] == 'I am a Kubernetes expert.'


def test_whole_document_edit_rechecks_only_new_sentences():
    m = DocModel(); d = build_resume(m, FACTS, RESUME, JD, REQS)
    n_before = m.calls.count('material_critic')
    extra = '- Led a Kubernetes migration for 40 services.\n- Mentored junior analysts on dashboard design.\n'
    d = recheck_edit(m, d, d['text'] + extra, FACTS, RESUME, JD)
    assert [u['text'] for u in flagged(d)] == ['Led a Kubernetes migration for 40 services.', 'Mentored junior analysts on dashboard design.']
    assert d['edited'] and not d['approved']
    assert m.calls.count('material_critic') == n_before + 1   # rules catch the first; one critic call for the other; unchanged lines are not re-sent
    d = recheck_edit(m, d, d['text'].replace(extra, ''), FACTS, RESUME, JD)
    assert not flagged(d)


def test_api_generate_review_approve_export(monkeypatch):
    monkeypatch.setattr(web, 'Model', DocModel); web.sessions.clear(); c = TestClient(web.app)
    s = c.post('/api/session', json={'resume': RESUME}).json(); p = '/api/session/' + s['session_id']
    assert c.post(p + '/documents/resume', json={}).status_code == 409        # needs a job
    c.post(p + '/job', json={'jd': JD})
    d = c.post(p + '/documents/letter', json={}).json()
    assert c.get(p + '/documents/letter/export?format=text').status_code == 409   # not approved
    r = c.post(p + '/documents/letter/approve', json={}); assert r.status_code == 409 and 'highlighted' in r.json()['detail']
    assert c.post(p + '/documents/letter/approve', json={'acknowledge_flags': True}).json()['approved']
    assert 'Dear Hiring Team at Acme' in c.get(p + '/documents/letter/export?format=text').json()['text']
    c.post(p + '/documents/resume', json={})
    edited = c.put(p + '/documents/resume', json={'text': c.get(p).json()['docs']['resume']['text'] + '- Led a Kubernetes migration.\n'}).json()
    assert len(flagged(edited)) == 1 and not edited['approved']
    edited = c.put(p + '/documents/resume', json={'text': edited['text'].replace('- Led a Kubernetes migration.\n', '')}).json()
    assert c.post(p + '/documents/resume/approve', json={}).json()['approved']
    docx = c.get(p + '/documents/resume/export?format=docx')
    assert docx.status_code == 200 and docx.content[:2] == b'PK' and 'resume-role.docx' in docx.headers['content-disposition']
    assert c.get(p + '/documents/resume/export?format=pdf').status_code == 400
    c.post(p + '/job', json={'jd': 'Another job requiring SQL'})              # new job: old documents are not reused
    assert c.get(p + '/documents/resume/export?format=text').status_code == 409


def test_helpers():
    assert candidate_name(RESUME) == 'Alex Rivera' and candidate_name('john@x.com') == ''
    assert [k for k, _ in blocks('NAME\n\nSKILLS\n- a\nplain')] == ['p', 'gap', 'h', 'li', 'p']


def test_skill_lines_reorder_without_adding():
    from documents import _skill_lines
    fs = [Fact(id='S1', quote='Programming Languages: Python, Java, C, SQL, R', experience='Skills', section='Skills', origin='resume'),
          Fact(id='S2', quote='Languages: Mandarin (Native), English (Fluent)', experience='Skills', section='Skills', origin='resume')]
    lines = _skill_lines(fs, 'Strong SQL and Python; R preferred. Clear communication.')
    assert lines[0]['text'] == 'Programming Languages: Python, SQL, R, Java, C' and lines[0]['changed']
    assert lines[1]['text'] == fs[1].quote and not lines[1]['changed']


def test_resume_file_drops_icon_junk_and_joins_wrapped_lines():
    from resume_file import _clean
    out = _clean('EXPERIENCE\n• h\n• Built agents (DFS, BFS, and Minimax with Alpha-\nBeta\nPruning) to solve search\n• Trained models with\nPyTorch daily.\nAcme Inc, NY')
    assert out.split('\n') == ['EXPERIENCE', '- Built agents (DFS, BFS, and Minimax with Alpha-Beta Pruning) to solve search',
                                '- Trained models with PyTorch daily.', 'Acme Inc, NY']


def test_transition_may_echo_skills_already_cited():
    sents = [Sent(text='I contributed to a Python OCR pipeline for scanned contracts.', sources=['F3']),
             Sent(text='This Python experience fits the role.', kind='transition'),
             Sent(text='This Kubernetes experience fits the role.', kind='transition')]
    found = check_sentences(DocModel(), sents, FACTS, JD)
    assert found[1] == [] and 'Kubernetes' in found[2][0]


def test_transition_cannot_claim_unbacked_qualities_and_jd_never_vouches():
    sents = [Sent(text='I contributed to a Python OCR pipeline for scanned contracts.', sources=['F3']),
             Sent(text='My extensive leadership experience makes me an ideal candidate.', kind='transition'),
             Sent(text='I have deep Kubernetes experience that this role requires.', kind='job', sources=['JD']),
             Sent(text='This role needs strong SQL skills.', kind='job', sources=['JD'])]
    m = DocModel(); found = check_sentences(m, sents, FACTS, JD + ' Required: Kubernetes.')
    assert found[0] == [] and found[3] == []
    assert found[1] == ['Unsupported leadership claim']       # no new tokens, but the transition critic catches it
    assert found[2] and sents[2].kind == 'fact' and 'JD' not in sents[2].sources   # first person: judged as a candidate claim


def test_edit_cannot_use_job_description_as_candidate_evidence():
    m = DocModel(); d = build_letter(m, FACTS, RESUME, JD + ' Required: Kubernetes.', REQS, {'company': 'Acme', 'title': 'Data Analyst'})
    d = recheck_edit(m, d, d['text'] + '\nI have Kubernetes experience.\n', FACTS, RESUME, JD + ' Required: Kubernetes.')
    assert 'I have Kubernetes experience.' in [u['text'] for u in flagged(d)]


def test_signoff_repeated_as_paragraph_is_removed():
    from documents import _drop_signoffs
    d = LetterDraft(greeting='Dear Hiring Team,', closing='Sincerely,\nAlex Rivera', paragraphs=[
        Para(sentences=[Sent(text='I am applying for the Data Analyst role.', kind='transition')]),
        Para(sentences=[Sent(text='Sincerely,\nAlex Rivera', kind='transition')])])
    assert len(_drop_signoffs(d).paragraphs) == 1


def test_number_words_match_abbreviations():
    from checks import numbers
    assert numbers('1.2 million rows and 40 percent') == numbers('1.2M rows and 40%')
    assert numbers('2 days') != numbers('2M days')
