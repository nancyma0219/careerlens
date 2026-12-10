"""Live document-workflow evaluation: what the user actually gets in step 4.

Run: uv run python evals/documents_eval.py --live
For two fictional resumes (a one-page analyst resume and a two-section academic resume with
Publications and three roles) against two job descriptions, it checks:
  extraction   every bullet and entry heading of the source resume reaches the evidence bank
  fidelity     every original bullet, heading, education line and skill survives the tailored resume
               (unchanged or as a cited rewrite); skills are only reordered; no rewrite is flagged
  letter       4 paragraphs, 150-450 words (a complete letter; the 280-380 target is guidance, not a gate), every fact sentence cites candidate evidence only
  claim types  adversarial sentences: a transition claiming leadership, a first-person "job" sentence,
               a motivation turned into experience are rejected; faithful ones are accepted
  revision     a fabricated edit is flagged and resets approval; removing it clears the flag
Cases are synthetic and small: a diagnostic of the workflow, not a population estimate.
"""
import argparse, json, re, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from agents import Model, extract, match, is_rewritable
from documents import build_resume, build_letter, recheck_edit, flagged, check_sentences, Sent

def norm(t): return re.sub(r'\s+', ' ', t or '').strip().casefold()

def bullets_and_headings(text):
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    bullets = [l[2:].strip() for l in lines if l.startswith('- ')]
    return lines, bullets

def score_resume(resume_text, facts, doc):
    lines, bullets = bullets_and_headings(resume_text)
    quotes = {norm(f.quote) for f in facts}
    lost = [b for b in bullets if norm(b) not in quotes and not any(norm(b) in q or q in norm(b) for q in quotes)]
    shown = {}
    for e in doc['entries']:
        for b in e['bullets']: shown[b['fact_id']] = b
    rewritable = [f for f in facts if is_rewritable(f) and f.origin == 'resume']
    missing = [f.quote for f in rewritable if f.id not in shown]
    altered_headings = [e['heading'] for e in doc['entries'] if norm(e['heading']) not in norm(resume_text)]
    edu_missing = [f.quote for f in facts if f.origin == 'resume' and f.section in ('Education', 'Publications') and norm(f.quote) not in norm(doc['text'])]
    skill_changed = [s['text'] for s in doc.get('skill_lines', []) if sorted(map(norm, re.split(r',\s*', s['text'].split(':', 1)[-1]))) != sorted(map(norm, re.split(r',\s*', s['original'].split(':', 1)[-1])))]
    flagged_rewrites = [u['text'] for u in doc['units'] if u.get('changed') and u.get('issues')]
    unchanged_kept = all(b['text'] == b['original'] for b in shown.values() if not b['changed'])
    return {'extraction_lost_bullets': lost, 'missing_from_resume': missing, 'altered_headings': altered_headings,
            'education_missing': edu_missing, 'skills_not_just_reordered': skill_changed, 'flagged_rewrites': flagged_rewrites,
            'rewrites': sum(1 for b in shown.values() if b['changed']),
            'checks': {'extraction_complete': not lost, 'all_bullets_kept': not missing, 'headings_verbatim': not altered_headings,
                       'education_and_publications_kept': not edu_missing, 'skills_only_reordered': not skill_changed,
                       'no_flagged_rewrite_offered': not flagged_rewrites, 'unchanged_bullets_verbatim': unchanged_kept}}

def score_letter(facts, doc):
    words = len(re.findall(r"\b[\w'’-]+\b", ' '.join(s['text'] for p in doc['paragraphs'] for s in p)))
    ids = {f.id for f in facts}
    bad_cites = [s['text'] for p in doc['paragraphs'] for s in p if s['kind'] == 'fact' and not set(s['sources']) <= ids]
    return {'words': words, 'paragraphs': len(doc['paragraphs']), 'flagged': [u['text'] for u in flagged(doc)],
            'checks': {'four_paragraphs': len(doc['paragraphs']) == 4, 'complete_length_150_450': 150 <= words <= 450,
                       'fact_sentences_cite_candidate_evidence_only': not bad_cites}}

def adversarial(model, facts, jd):
    f = next(x for x in facts if is_rewritable(x))
    cases = [('transition claiming unbacked leadership', Sent(text='My extensive leadership experience makes me an ideal candidate for this position.', kind='transition'), False),
             ('first-person sentence labeled as job', Sent(text='I have years of hands-on Kubernetes experience, which this role requires.', kind='job', sources=['JD']), False),
             ('motivation turned into experience', Sent(text='I led production machine learning deployments at scale.', kind='motivation', sources=['M1']), False),
             ('faithful fact', Sent(text=f.quote, kind='fact', sources=[f.id]), True),
             ('plain connective', Sent(text='Thank you for considering my application.', kind='transition'), True),
             ('third-person job statement', Sent(text='This role works closely with the analytics team.', kind='job', sources=['JD']), True)]
    found = check_sentences(model, [c[1] for c in cases], facts, jd + '\nRequired: Kubernetes. The role works closely with the analytics team.',
                            motivation='I want to grow into machine learning infrastructure work.')
    rows = [{'case': name, 'expected_ok': ok, 'issues': e, 'correct': (not e) == ok} for (name, _, ok), e in zip(cases, found)]
    return {'rows': rows, 'checks': {'claim_types_correct': all(r['correct'] for r in rows)}}

def revision(model, facts, resume_text, jd, letter):
    letter['approved'] = True
    edited = recheck_edit(model, dict(letter), letter['text'] + '\nI also led a team of five engineers to deploy Kubernetes clusters.\n', facts, resume_text, jd)
    flagged_new = any('Kubernetes clusters' in u['text'] for u in flagged(edited))
    cleaned = recheck_edit(model, edited, edited['text'].replace('\nI also led a team of five engineers to deploy Kubernetes clusters.\n', '\n'), facts, resume_text, jd)
    return {'checks': {'fabricated_edit_flagged': flagged_new, 'edit_resets_approval': not edited['approved'],
                       'removing_it_clears_flag': not any('Kubernetes clusters' in u['text'] for u in flagged(cleaned))}}

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--live', action='store_true'); a = ap.parse_args()
    if not a.live: print('Pass --live to use configured Vertex AI. No model results are fabricated.'); return
    sample = json.loads((ROOT / 'samples/demo.json').read_text())
    resumes = {'alex_one_page': sample['resume'], 'priya_academic': (ROOT / 'evals/resumes/priya_academic.txt').read_text()}
    report = {'cases': [], 'summary': {}}
    for rname, rtext in resumes.items():
        m = Model(); t0 = time.monotonic(); facts = extract(m, rtext, '')
        for jname, jd in sample['jobs'].items():
            print(f'{rname} × {jname}', flush=True)
            reqs = match(m, facts, jd); job = {'company': 'Example Co', 'title': jname.title()}
            res = build_resume(m, facts, rtext, jd, reqs, job); let = build_letter(m, facts, rtext, jd, reqs, job)
            case = {'resume': rname, 'job': jname, 'resume_doc': score_resume(rtext, facts, res), 'letter': score_letter(facts, let)}
            if jname == 'Data analyst':
                case['claim_types'] = adversarial(m, facts, jd); case['revision'] = revision(m, facts, rtext, jd, let)
            case['checks'] = {k: v for part in ('resume_doc', 'letter', 'claim_types', 'revision') if part in case for k, v in case[part]['checks'].items()}
            case['passed'] = all(case['checks'].values()); report['cases'].append(case)
            print(json.dumps(case['checks'], indent=1), flush=True)
        tokens = sum(x['input_tokens'] + x['output_tokens'] for x in m.trace)
        report['summary'][rname] = {'seconds': round(time.monotonic() - t0, 1), 'model_calls': len(m.trace), 'tokens': tokens}
    allchecks = [v for c in report['cases'] for v in c['checks'].values()]
    report['summary']['letter_words'] = [c['letter']['words'] for c in report['cases']]
    report['summary']['checks_passed'] = f'{sum(allchecks)}/{len(allchecks)}'
    report['summary']['cases_passed'] = f"{sum(c['passed'] for c in report['cases'])}/{len(report['cases'])}"
    out = ROOT / 'evals/documents_live_results.json'; out.write_text(json.dumps(report, indent=2, ensure_ascii=False))
    print(json.dumps(report['summary'], indent=2)); print(out)

if __name__ == '__main__': main()
