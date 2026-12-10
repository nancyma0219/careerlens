from eligibility import Preferences, assess
from jobs import Posting
def post(text,title='Data Analyst'): return Posting(id='g:x:1',source='greenhouse',board='x',company='X',title=title,text=text)
def test_multi_year_minimum_conflicts_with_early_career():
    p=post('Required:\n- 3–5 years of work experience in B2B sales strategy\n- SQL')
    assert assess(p,Preferences(stage='early_career'))['eligibility']=='conflict'
    assert assess(p,Preferences(stage='any'))['eligibility']=='review'
def test_soft_or_short_requirements_stay_reviewable():
    assert assess(post('Required: 1+ years of experience with SQL'),Preferences(stage='early_career'))['eligibility']!='conflict'
    assert assess(post('Required: 3+ years of experience or equivalent coursework'),Preferences(stage='early_career'))['eligibility']!='conflict'
    assert assess(post('Preferred: 5+ years of experience'),Preferences(stage='early_career'))['eligibility']!='conflict'


def test_real_posting_phrasings_from_live_run():
    # Wording seen on live Stripe postings during manual testing.
    early=Preferences(stage='early_career')
    assert assess(post('Required:\n- 3–5 years of work experience in B2B sales strategy and operations and/or business analytics'),early)['eligibility']=='conflict'
    assert assess(post('What you need:\n- 5+ years in an analytics engineering or data analyst role, preferably in a SaaS company'),early)['eligibility']=='conflict'
    assert assess(post("Minimum of 4 years' experience in data"),early)['eligibility']=='conflict'
    assert assess(post("Bachelor's degree or 4 years of equivalent experience"),early)['eligibility']!='conflict'
    assert assess(post('This team was founded 3 years ago and the role is new.'),early)['eligibility']!='conflict'
