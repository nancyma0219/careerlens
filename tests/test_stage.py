from types import SimpleNamespace as P
from eligibility import assess, Preferences

def job(title, text): return P(title=title, text=text, snippet=False)

def test_entry_level_full_time_combines_both_filters():
    new_grad = Preferences(stage='new_grad')
    assert assess(job('Data Analyst Intern', 'SQL'), new_grad)['eligibility'] == 'conflict'
    assert assess(job('Senior Data Analyst', 'SQL'), new_grad)['eligibility'] == 'conflict'
    assert assess(job('Data Analyst', 'Minimum 3 years of professional experience'), new_grad)['eligibility'] == 'conflict'
    assert assess(job('Data Analyst', 'SQL and Python'), new_grad)['eligibility'] == 'review'   # employment type unconfirmed

def test_either_entry_level_keeps_internships():
    assert assess(job('Data Analyst Intern', 'SQL'), Preferences(stage='early_career'))['eligibility'] == 'no_known_conflict'
