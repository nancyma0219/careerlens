"""Complete application documents: a tailored resume and a full cover letter.

Both are generated as whole documents and then checked sentence by sentence (rules, then the
independent critic). Problems are highlighted, not hidden: the candidate reviews the whole
document, may edit it freely, and approves it once before export. Edited or new sentences are
re-checked against the evidence bank on save.
"""
import json, re, secrets
from typing import Literal
from pydantic import BaseModel, Field
from agents import dump, run_verified, is_education, is_rewritable
from career import Claim, audit_claims
from schemas import Audit
from checks import skills, numbers, positive_skills, SKILLS
from schemas import Fact

SECTION_TITLES = {'EDUCATION', 'EXPERIENCE', 'PROJECTS', 'SKILLS', 'SUMMARY', 'WORK EXPERIENCE', 'PROFESSIONAL EXPERIENCE',
                  'RESEARCH', 'LEADERSHIP', 'ACTIVITIES', 'CERTIFICATIONS', 'PUBLICATIONS', 'AWARDS', 'INTERESTS', 'OTHER'}


class Sent(BaseModel):
    text: str
    sources: list[str] = Field(default_factory=list)
    kind: Literal['fact', 'job', 'motivation', 'transition'] = 'fact'


class Para(BaseModel):
    sentences: list[Sent]


class LetterDraft(BaseModel):
    greeting: str
    paragraphs: list[Para]
    closing: str


class SummaryDraft(BaseModel):
    sentences: list[Sent]


# ---------------------------------------------------------------------------
# Checking

def _job_fact(jd):
    return Fact(id='JD', quote=(jd or '')[:6000], experience='Job description (employer-provided text)', origin='user', section='Other')


def _motivation_fact(motivation):
    return Fact(id='M1', quote=motivation.strip(), experience='Application motivation (user-stated intent only)', origin='user', section='Other') if motivation.strip() else None


FIRST_PERSON = re.compile(r"\b(?:I|I'm|I've|I'd|my|me|mine|myself)\b", re.I)

TRANSITION_CRITIC = ('These are connecting sentences from a cover letter. For each one, judge ONLY what it says about the candidate. '
                     'Accept it when it makes no claim about the candidate (greetings, "I am applying for", thanks, interest in '
                     'discussing) or when every claim about the candidate (experience, skills, traits, seniority, achievements, '
                     'scope) is supported by the evidence quotes given. Reject unsupported qualities or inflation such as '
                     '"extensive leadership experience", "expert", "led teams", "years of experience" when the quotes do not say '
                     'so. The job description is never evidence about the candidate. Return one verdict per input, in order.')


def _transition_audit(model, sents, idx, evidence):
    if not idx: return {}
    verdicts = model.call('transition_critic', Audit, TRANSITION_CRITIC,
                          [{'sentence': sents[i].text, 'evidence': evidence} for i in idx]).verdicts
    if len(verdicts) != len(idx): return {i: ['Critic count mismatch.'] for i in idx}
    return {i: ([] if v.supported and not v.issues else (v.issues or ['Claims something about you that your evidence does not show.']))
            for i, v in zip(idx, verdicts)}


JOB_CRITIC = ('These sentences from a cover letter describe the employer or the role. For each one, accept it when the job '
              'description states or clearly paraphrases what it says (a summary of the role, the team, the product, or what '
              'the posting asks for). Reject it when it adds facts about the employer that the job description does not '
              'contain, or when it claims anything about the candidate. Return one verdict per input, in order.')


def _job_audit(model, sents, idx, jd):
    if not idx: return {}
    verdicts = model.call('job_critic', Audit, JOB_CRITIC, {'job_description': jd, 'sentences': [sents[i].text for i in idx]}).verdicts
    if len(verdicts) != len(idx): return {i: ['Critic count mismatch.'] for i in idx}
    return {i: ([] if v.supported and not v.issues else (v.issues or ['Not stated in the job description.'])) for i, v in zip(idx, verdicts)}


def check_sentences(model, sents, facts, jd='', motivation=''):
    """Issues per sentence. Every sentence is checked; the evidence it may rely on depends on its kind.

    fact        -> the candidate's own evidence (cited ids), rules + critic
    job         -> the job description only; a job sentence that talks about the candidate ("I", "my")
                   is checked as a fact sentence instead, so the JD can never vouch for the candidate
    motivation  -> the user's own stated motivation only (never a past accomplishment)
    transition  -> may echo skills/numbers the letter already backs with cited evidence, nothing new,
                   and a separate critic checks any implied claim (e.g. "extensive leadership experience")
    """
    bank = list(facts) + [_job_fact(jd)] + ([_motivation_fact(motivation)] if motivation.strip() else [])
    by_id = {f.id: f for f in bank}; cand_ids = [f.id for f in facts]
    issues = [[] for _ in sents]; to_audit = []; transitions = []
    cited = [x for s in sents if s.kind == 'fact' for x in s.sources if x in by_id and x not in ('JD', 'M1')]
    echo = ' '.join(by_id[x].quote for x in cited)
    echo_skills = {k.casefold() for k in skills(echo)}; echo_numbers = set(numbers(echo))
    for i, s in enumerate(sents):
        if s.kind == 'transition':
            new_skills = sorted(k for k in skills(s.text) if k.casefold() not in echo_skills)
            new_numbers = sorted(n for n in numbers(s.text) if n not in echo_numbers)
            if new_skills or new_numbers:
                issues[i] = ['States a skill or number without citing evidence: ' + ', '.join(new_skills + new_numbers)]
            else: transitions.append(i)
            continue
        if s.kind == 'job':
            if FIRST_PERSON.search(s.text):  # about the candidate: the JD is not evidence for that
                s.sources = [x for x in s.sources if x not in ('JD',)] or cand_ids
                s.kind = 'fact'
            else: s.sources = ['JD']
        if s.kind == 'fact': s.sources = [x for x in s.sources if x != 'JD'] or s.sources
        if s.kind == 'motivation' and not motivation.strip():
            issues[i] = ['No motivation was provided, so this personal reason may be invented.']; continue
        if s.kind == 'motivation': s.sources = ['M1']
        to_audit.append(i)
    jobs = [i for i in to_audit if sents[i].kind == 'job']; to_audit = [i for i in to_audit if i not in jobs]
    if to_audit:
        found = audit_claims(model, [Claim(text=sents[i].text, sources=sents[i].sources) for i in to_audit], bank)
        for i, e in zip(to_audit, found): issues[i] = e
    for i, e in _job_audit(model, sents, jobs, jd).items(): issues[i] = e
    quotes = [by_id[x].quote for x in dict.fromkeys(cited)] or [f.quote for f in facts][:30]
    for i, e in _transition_audit(model, sents, transitions, quotes).items(): issues[i] = e
    return issues


def _norm(t):
    return re.sub(r'\s+', ' ', (t or '')).strip().rstrip('.').casefold()


def split_sentences(text):
    parts = re.split(r'(?<=[.!?])\s+(?=[A-Z0-9"“(])', (text or '').strip())
    return [p.strip() for p in parts if p.strip()]


# ---------------------------------------------------------------------------
# Resume

def _header_lines(resume_text, facts):
    """Lines above the first section title or first extracted entry: name and contact details."""
    marks = {_norm(f.experience) for f in facts} | {_norm(f.quote) for f in facts}
    out = []
    for line in (resume_text or '').splitlines():
        clean = line.strip().lstrip('-•* ').strip()
        if clean.upper().rstrip(':') in SECTION_TITLES or _norm(clean) in marks: break
        if clean.lower().startswith('experience:'): break
        out.append(line.rstrip())
    while out and not out[-1].strip(): out.pop()
    return out[:6]


def _skill_inventory(facts, jd):
    """Skills the candidate has evidence for, JD-relevant first. Deterministic: no model call."""
    found = {}
    for f in facts:
        for s in positive_skills(f.quote): found.setdefault(s, set()).add(f.id)
        if getattr(f, 'section', '') == 'Skills':
            for raw in re.split(r'[,;·|]', re.sub(r'\(([^)]*)\)', r', \1', f.quote)):
                name = raw.strip().strip('.').strip()
                if 1 < len(name) <= 40: found.setdefault(name, set()).add(f.id)
    canon = {}
    for name, ids in found.items():
        key = name.casefold()
        if key in canon: canon[key][1].update(ids)
        else: canon[key] = [name, set(ids)]
    jd_l = (jd or '').casefold()
    items = [{'name': n, 'sources': sorted(ids), 'in_job': re.search(r'(?<![\w+])' + re.escape(n.casefold()) + r'(?![\w+])', jd_l) is not None}
             for n, ids in canon.values()]
    return sorted(items, key=lambda x: (not x['in_job'], x['name'].casefold()))[:18]


def _in_job(name, jd):
    name = name.strip()
    if not name: return False
    if len(name) <= 2:  # "R", "C", "Go": case-sensitive, whole word only
        return re.search(r'(?<![\w+#])' + re.escape(name) + r'(?![\w+#])', jd or '') is not None
    return re.search(r'(?<![\w+#])' + re.escape(name.casefold()) + r'(?![\w+#])', (jd or '').casefold()) is not None


def _skill_lines(facts, jd):
    """The candidate's own skills lines, with items that appear in the job moved to the front.

    Nothing is added or renamed: this only reorders what the resume already says."""
    out = []
    for f in facts:
        if getattr(f, 'section', '') != 'Skills' or f.origin != 'resume': continue
        label, sep, rest = f.quote.partition(':')
        if not sep or len(label) > 40: label, rest = '', f.quote
        items, depth, cur = [], 0, ''
        for ch in rest:  # split on commas that are not inside parentheses
            depth += ch == '('; depth -= ch == ')'
            if ch in ',;' and depth <= 0: items.append(cur.strip()); cur = ''
            else: cur += ch
        items.append(cur.strip()); items = [i.strip(' .') for i in items if i.strip(' .')]
        base = lambda i: re.sub(r'\s*\(.*\)$', '', i)
        inner = lambda i: [p.strip() for g in re.findall(r'\(([^)]*)\)', i) for p in g.split(',')]
        hits = [i for i in items if _in_job(base(i), jd) or any(_in_job(p, jd) for p in inner(i))]
        ordered = hits + [i for i in items if i not in hits]
        text = (label.strip() + ': ' if label else '') + ', '.join(ordered)
        out.append({'label': label.strip(), 'original': f.quote, 'text': text, 'matches': hits, 'sources': [f.id],
                    'changed': ordered != items})
    out.sort(key=lambda x: -len(x['matches']))
    return out


def _relevance(facts, requirements):
    weight = {}
    for r in requirements or []:
        r = r if isinstance(r, dict) else r.model_dump()
        w = (2 if r.get('priority') == 'required' else 1) * (1 if r.get('status') == 'supported' else .5 if r.get('status') == 'partial' else 0)
        for s in r.get('sources', []): weight[s] = weight.get(s, 0) + w
    return weight


SUMMARY_PROMPT = ('Write a 2-sentence professional summary for the top of this resume, tailored to the job. Resume style: no '
                  '"I", "my" or "me"; start with a noun phrase such as "Data science M.S. student at Columbia with ...". At most 30 '
                  'words per sentence. Sentence 1: degree/stage plus the strongest experience for this job; sentence 2: the tools or '
                  'results most relevant to the job. Each sentence must be kind "fact" and cite the fact ids it relies on; do not '
                  'mention the employer or claim anything the quotes do not state. No skills, tools or numbers that the cited quotes '
                  'do not contain.')


def build_resume(model, facts, resume_text, jd, requirements, job=None):
    bullets, history = run_verified(model, facts, jd, requirements)
    by_id = {b['original_id']: b for b in bullets}
    rel = _relevance(facts, requirements)
    groups = {}
    for f in facts:
        if not is_rewritable(f): continue
        b = by_id.get(f.id)
        groups.setdefault((getattr(f, 'section', 'Experience'), f.experience), []).append({
            'fact_id': f.id, 'original': f.quote, 'text': b['text'] if b else f.quote, 'sources': b['sources'] if b else [f.id],
            'changed': bool(b and b['status'] == 'pending'), 'reason': (b or {}).get('reason', ''), 'relevance': rel.get(f.id, 0)})
    order = {'Experience': 0, 'Projects': 1, 'Other': 2}
    entries = []
    for (section, heading), items in groups.items():
        items.sort(key=lambda x: -x['relevance'])  # most relevant bullet first, original order otherwise
        entries.append({'section': section, 'heading': heading, 'bullets': items, 'relevance': sum(x['relevance'] for x in items)})
    entries.sort(key=lambda e: (order.get(e['section'], 3), -e['relevance']))
    education = {}; publications = [f.quote for f in facts if f.origin == 'resume' and getattr(f, 'section', '') == 'Publications']
    for f in facts:
        if f.origin == 'resume' and is_education(f): education.setdefault(f.experience, []).append(f.quote)
    # Summary: generated, then checked; one revision with feedback, keep the better round.
    summary, flags, best = [], [], None; feedback = []
    for _ in range(2):
        draft = model.call('resume_summary', SummaryDraft, SUMMARY_PROMPT + ' Revise using feedback if given.',
                           {'facts': dump(facts), 'jd': jd, 'job': job or {}, 'feedback': feedback}).sentences[:2]
        found = check_sentences(model, draft, facts, jd)
        if best is None or sum(not e for e in found) >= sum(not e for e in best[1]): best = (draft, found)
        if draft and not any(found): break
        feedback = [{'text': s.text, 'issues': e} for s, e in zip(draft, found) if e]
    for s, e in zip(*best):
        summary.append({'text': s.text, 'sources': s.sources, 'kind': s.kind, 'issues': e})
    first_seen = list(dict.fromkeys(f.experience for f in facts if is_rewritable(f)))
    original_order = {s: [h for h in first_seen if any(e['heading'] == h and e['section'] == s for e in entries)] for s in ('Experience', 'Projects', 'Other')}
    new_order = {s: [e['heading'] for e in entries if e['section'] == s] for s in ('Experience', 'Projects', 'Other')}
    doc = {'kind': 'resume', 'id': secrets.token_urlsafe(8), 'job': job, 'header': _header_lines(resume_text, facts),
           'summary': summary, 'skills': _skill_inventory(facts, jd), 'skill_lines': _skill_lines(facts, jd), 'entries': entries,
           'order_changed': {s: new_order[s] for s in new_order if new_order[s] != original_order[s]}, 'education': education, 'publications': publications,
           'history': history, 'approved': False, 'edited': False}
    doc['text'] = render_resume_text(doc)
    doc['units'] = resume_units(doc)
    return doc


def render_resume_text(doc):
    out = list(doc['header'])
    if doc['summary']:
        out += ['', 'SUMMARY', ' '.join(s['text'] for s in doc['summary'])]
    if doc.get('skill_lines'):
        out += ['', 'SKILLS'] + [s['text'] for s in doc['skill_lines']]
    elif doc['skills']:
        out += ['', 'SKILLS', ', '.join(s['name'] for s in doc['skills'])]
    for section in ('Experience', 'Projects', 'Other'):
        rows = [e for e in doc['entries'] if e['section'] == section]
        if not rows: continue
        out += ['', section.upper()]
        for e in rows:
            out.append(e['heading'])
            out += ['- ' + b['text'] for b in e['bullets']]
    if doc['education']:
        out += ['', 'EDUCATION']
        for heading, lines in doc['education'].items():
            out.append(heading)
            out += ['- ' + l for l in lines if _norm(l) != _norm(heading)]
    if doc.get('publications'):  # kept verbatim: citations are never rewritten
        out += ['', 'PUBLICATIONS'] + ['- ' + p for p in doc['publications']]
    return '\n'.join(out).strip() + '\n'


def resume_units(doc):
    """Every checkable line of the generated resume with its sources and status."""
    units = []
    for s in doc['summary']:
        units.append({'text': s['text'], 'sources': s['sources'], 'issues': s['issues'], 'origin': 'summary'})
    for e in doc['entries']:
        for b in e['bullets']:
            units.append({'text': b['text'], 'sources': b['sources'], 'issues': [], 'origin': 'bullet', 'changed': b['changed'],
                          'reason': b['reason'], 'original': b['original']})
    return units


# ---------------------------------------------------------------------------
# Cover letter

LETTER_PROMPT = ('Write a complete, natural cover letter for this job, as structured sentences, 280-380 words in total '
                 '(opening ~50 words, paragraph 2 ~110, paragraph 3 ~100, closing ~45); a letter under 250 words is too short. '
                 'greeting: "Dear Hiring Team at <Company>," (or "Dear Hiring Manager," if the company is unknown). paragraphs: '
                 'exactly 4. (1) Opening, 2-3 sentences: the exact role title and company, the candidate\'s current stage (degree, '
                 'school), and what in the job description matches their background. (2) Evidence, 3-5 sentences: the experience '
                 'most relevant to the job\'s top required qualifications, with concrete specifics from the quotes (what was built, '
                 'tools, scale, outcomes) and why it matters for this role. (3) Evidence, 3-5 sentences: a second experience or '
                 'project covering different requirements, again with specifics. (4) Close, 2-3 sentences: what the candidate would '
                 'bring, interest in discussing the role, thanks. Each sentence has a kind: "fact" = about the candidate, cite fact ids; '
                 '"job" = about the employer or role, only what the job description says, cite ["JD"]; "motivation" = a personal '
                 'reason, only from the user-stated motivation, cite ["M1"]; "transition" = connective wording with no factual claim '
                 '(no skills, tools or numbers). Never invent experience, ownership, numbers, company facts or motivations. Do not '
                 'copy resume bullets verbatim; write flowing prose. closing: "Sincerely,\\n<candidate name>" using the name given, '
                 'or "Sincerely," if none. Revise using feedback if given.')


def candidate_name(resume_text):
    for line in (resume_text or '').splitlines():
        line = line.strip()
        if line:
            name = re.split(r'[|·,]', line)[0].strip()
            return name.title() if 2 <= len(name) <= 40 and not re.search(r'\d|@', name) else ''
    return ''


SIGNOFF = re.compile(r'^\s*(sincerely|best regards|kind regards|warm regards|regards|best|respectfully|yours (truly|sincerely)|thank you)\s*,?\s*(\n.*)?$', re.I | re.S)


def _drop_signoffs(draft):
    """The model sometimes repeats the greeting or sign-off as a paragraph; those belong in their own fields."""
    keep = []
    for p in draft.paragraphs:
        texts = [s.text.strip() for s in p.sentences]
        if texts and all(SIGNOFF.match(t) or t.startswith('Dear ') or t == draft.closing.strip() for t in texts): continue
        keep.append(p)
    return draft.model_copy(update={'paragraphs': keep})


def build_letter(model, facts, resume_text, jd, requirements, job=None, motivation=''):
    company = (job or {}).get('company', '')
    data = {'facts': dump(facts), 'jd': jd, 'job': job or {}, 'company': company, 'candidate_name': candidate_name(resume_text),
            'motivation_M1': motivation.strip(), 'requirements': [r if isinstance(r, dict) else r.model_dump() for r in (requirements or [])]}
    best, feedback, history = None, [], []
    for attempt in range(3):
        if attempt == 2 and not (best and best[2][:2] == (0, True)): break  # third round only to fix length
        draft = _drop_signoffs(model.call('letter_generate', LetterDraft, LETTER_PROMPT, {**data, 'feedback': feedback}))
        sents = [s for p in draft.paragraphs for s in p.sentences]
        found = check_sentences(model, sents, facts, jd, motivation)
        history += [{'round': attempt + 1, 'text': s.text, 'issues': e} for s, e in zip(sents, found)]
        bad = sum(1 for e in found if e)
        words = sum(len(s.text.split()) for s in sents)
        short = words < 230 or len(draft.paragraphs) != 4
        score = (bad, short, -min(words, 380))  # fewest flags, then right structure, then closer to full length
        if sents and (best is None or score <= best[2]): best = (draft, found, score)
        if sents and not bad and not short: break
        feedback = [{'text': s.text, 'issues': e} for s, e in zip(sents, found) if e]
        if short:
            used = {x for s in sents for x in s.sources}
            unused = [{'id': f.id, 'experience': f.experience, 'quote': f.quote} for f in facts
                      if f.id not in used and getattr(f, 'section', '') not in ('Skills', 'Education')][:8]
            per = [sum(len(s.text.split()) for s in p.sentences) for p in draft.paragraphs]
            feedback.append({'text': f'(whole letter: {words} words; paragraph lengths {per})',
                             'issues': ['Too short. Keep every verified sentence above and expand to exactly 4 paragraphs and 280-380 words: '
                                        'opening ~50 words, paragraph 2 ~110 words, paragraph 3 ~100 words, closing ~45 words. Add concrete '
                                        'detail (what was built, tools, scale, results) by citing more quotes, for example these unused ones: '
                                        + json.dumps(unused, ensure_ascii=False) + '. Greeting and sign-off stay in their own fields.']})
    if best is None: raise ValueError('The model did not return a letter. Try again.')
    draft, found, _ = best
    paragraphs, k = [], 0
    for p in draft.paragraphs:
        row = []
        for s in p.sentences:
            row.append({'text': s.text, 'sources': s.sources, 'kind': s.kind, 'issues': found[k]}); k += 1
        paragraphs.append(row)
    doc = {'kind': 'letter', 'id': secrets.token_urlsafe(8), 'job': job, 'greeting': draft.greeting.strip(), 'paragraphs': paragraphs,
           'closing': draft.closing.strip(), 'motivation': motivation.strip(), 'history': history, 'approved': False, 'edited': False}
    doc['text'] = render_letter_text(doc)
    doc['units'] = [dict(s, origin='letter') for p in paragraphs for s in p]
    return doc


def render_letter_text(doc):
    body = ['\n'.join([' '.join(s['text'] for s in p)]) for p in doc['paragraphs']]
    return '\n\n'.join([doc['greeting'], *body, doc['closing']]).strip() + '\n'


def letter_claims(doc):
    """Legacy view used by the agent eval: every factual sentence with its status."""
    return [{'id': i, 'text': u['text'], 'sources': u['sources'], 'status': 'blocked' if u['issues'] else 'pending', 'issues': u['issues']}
            for i, u in enumerate(doc['units']) if u.get('kind', 'fact') != 'transition']


# ---------------------------------------------------------------------------
# Whole-document edits

def _units_of_text(kind, text):
    if kind == 'resume':
        rows = []
        for line in text.splitlines():
            t = line.strip()
            if not t: continue
            rows.append(t[2:].strip() if t.startswith('- ') else t)
        return rows
    return [s for block in re.split(r'\n\s*\n', text) for s in split_sentences(block.replace('\n', ' '))]


def recheck_edit(model, doc, new_text, facts, resume_text, jd):
    """Keep statuses of unchanged sentences; check new or changed ones against all evidence.

    Lines copied verbatim from the original resume (headings, contact details, education) and
    known skill names are accepted as the candidate's own words."""
    known = {_norm(u['text']): u for u in doc['units']}
    original_lines = {_norm(l.strip().lstrip('-•* ')) for l in (resume_text or '').splitlines() if l.strip()}
    structural = {_norm(t) for t in SECTION_TITLES} | {_norm(doc.get('greeting', ''))} | {_norm(l) for l in (doc.get('closing') or '').splitlines()}
    skills_line = {_norm(', '.join(s['name'] for s in doc.get('skills', [])))}
    units, fresh = [], []
    for t in _units_of_text(doc['kind'], new_text):
        n = _norm(t)
        if n in known: units.append(dict(known[n]))
        elif n in original_lines or n in structural or n in skills_line or not n: continue
        else:
            u = {'text': t, 'sources': [f.id for f in facts], 'issues': [], 'origin': 'edit', 'kind': 'fact'}
            units.append(u); fresh.append(u)
    if fresh:
        # Edited lines are first checked as claims about the candidate, against the candidate's evidence only
        # (plus their stated motivation). Only a line that does not talk about the candidate may instead be
        # backed by the job description. The JD never vouches for the candidate.
        mot = _motivation_fact(doc.get('motivation', '')) if doc.get('motivation') else None
        cand = list(facts) + ([mot] if mot else [])
        found = audit_claims(model, [Claim(text=u['text'], sources=[f.id for f in cand]) for u in fresh], cand)
        company = ((doc.get('job') or {}).get('company') or '').casefold()
        about_job = lambda t: bool(re.search(r'\b(?:role|position|team|company|job|your|you|the posting|this opportunity)\b', t, re.I)
                                   or (company and company in t.casefold()))
        retry = [k for k, (u, e) in enumerate(zip(fresh, found))
                 if e and doc['kind'] == 'letter' and not FIRST_PERSON.search(u['text']) and about_job(u['text'])]
        if retry and jd.strip():
            res = _job_audit(model, [Sent(text=fresh[k]['text'], kind='job') for k in retry], list(range(len(retry))), jd)
            again = [res[n] for n in range(len(retry))]
            for k, e in zip(retry, again):
                if not e: found[k] = []; fresh[k].update(kind='job', sources=['JD'])
        for u, e in zip(fresh, found): u['issues'] = e
    doc.update(text=new_text if new_text.endswith('\n') else new_text + '\n', units=units, edited=True, approved=False)
    return doc


def flagged(doc):
    return [u for u in doc['units'] if u['issues']]


# ---------------------------------------------------------------------------
# Rendering for export

def blocks(text):
    """Plain text to simple blocks: ('h', title) for ALL-CAPS section titles, ('li', text) for '- ' bullets, ('p', text)."""
    out = []
    for line in (text or '').splitlines():
        t = line.rstrip()
        if not t.strip(): out.append(('gap', '')); continue
        s = t.strip()
        if s.upper() == s and s.upper().rstrip(':') in SECTION_TITLES: out.append(('h', s.rstrip(':')))
        elif s.startswith(('- ', '• ')): out.append(('li', s[2:].strip()))
        else: out.append(('p', s))
    return out


def to_docx(doc):
    import io
    from docx import Document
    from docx.shared import Pt, Inches
    d = Document()
    for sec in d.sections: sec.top_margin = sec.bottom_margin = Inches(0.7); sec.left_margin = sec.right_margin = Inches(0.8)
    style = d.styles['Normal']; style.font.name = 'Calibri'; style.font.size = Pt(11)
    first = True
    for kind, text in blocks(doc['text']):
        if kind == 'gap': continue
        if kind == 'h':
            p = d.add_paragraph(); r = p.add_run(text); r.bold = True; r.font.size = Pt(11.5)
            p.paragraph_format.space_before = Pt(10); p.paragraph_format.space_after = Pt(2)
        elif kind == 'li':
            p = d.add_paragraph(text, style='List Bullet'); p.paragraph_format.space_after = Pt(1)
        else:
            p = d.add_paragraph()
            r = p.add_run(text)
            if doc['kind'] == 'resume' and first: r.bold = True; r.font.size = Pt(16)
            p.paragraph_format.space_after = Pt(2 if doc['kind'] == 'resume' else 8)
        first = False
    buf = io.BytesIO(); d.save(buf); return buf.getvalue()
