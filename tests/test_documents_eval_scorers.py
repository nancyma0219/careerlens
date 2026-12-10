"""The live document eval's scorers, exercised with the scripted model double (no network)."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / 'evals'))
from documents_eval import score_resume, score_letter, adversarial, revision
from test_documents import DocModel, FACTS, RESUME, JD, REQS
from documents import build_resume, build_letter

def test_scorers_on_double():
    m = DocModel()
    r = score_resume(RESUME, FACTS, build_resume(m, FACTS, RESUME, JD, REQS, {'company': 'Acme'}))
    assert r['checks']['all_bullets_kept'] and r['checks']['headings_verbatim'] and r['checks']['unchanged_bullets_verbatim']
    letter = build_letter(m, FACTS, RESUME, JD, REQS, {'company': 'Acme'})
    l = score_letter(FACTS, letter)
    assert l['checks']['fact_sentences_cite_candidate_evidence_only'] and not l['checks']['complete_length_150_450']  # the double's letter is short
    a = adversarial(m, FACTS, JD)
    assert {row['case']: row['correct'] for row in a['rows']}['transition claiming unbacked leadership']
    assert all(revision(m, FACTS, RESUME, JD, letter)['checks'].values())
