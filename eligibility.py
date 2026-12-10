"""Conservative, deterministic policy. Unknown is not ineligible; no inferred visa status."""
import re
from pydantic import BaseModel, Field
from typing import Literal

class Preferences(BaseModel):
    stage: Literal['any','early_career','internship','full_time','new_grad'] = 'any'
    years: float | None = Field(default=None, ge=0, le=60)
    sponsorship: Literal['unknown','needed','not_needed'] = 'unknown'

STAGE_NAME = {'early_career': 'entry-level', 'internship': 'internship', 'new_grad': 'entry-level full-time', 'full_time': 'full-time', 'any': ''}
SENIOR = re.compile(r'\b(?:senior|sr\.?|staff|principal|director|head of|vice president|vp|manager|lead)\b', re.I)
YEARS = re.compile(r"\b(?:at least\s+|minimum(?:\s+of)?\s+)?(\d{1,2})(?:\s*(?:[-–]|to)\s*\d{1,2})?\s*\+?\s*years?'?[^.;\n]{0,80}?\b(?:experience|role|roles|position|positions)\b", re.I)
# Wording that makes a years requirement negotiable rather than a hard minimum.
SOFT = re.compile(r"\bequivalent\b|\bor (?:a |an )?(?:related |relevant )?(?:degree|coursework|education|internships?)\b", re.I)
NO_SPONSOR = re.compile(r'\b(?:no (?:visa |employment |immigration )?sponsorship|(?:cannot|can not|unable to|will not|do not|does not)\s+(?:offer |provide |support |consider |require |be able to provide )?(?:visa |employment |immigration )?sponsor(?:ship)?|(?:without|not require)\s+(?:future |visa |employment )?sponsorship)\b', re.I)

def assess(posting, pref):
    """Known explicit conflicts block automatic drafts. Unknown eligibility remains reviewable."""
    title, text = posting.title, posting.text
    blocked, review = [], []
    internship = bool(re.search(r'\b(?:intern|internship|co-op)\b',title,re.I))
    entry = pref.stage in ('early_career','internship','new_grad')  # entry level: senior titles and 3+ years conflict
    full = pref.stage in ('full_time','new_grad')
    if entry and SENIOR.search(title): blocked.append('Title conflicts with selected career stage: '+title)
    if pref.stage=='internship' and not internship: blocked.append('Title does not indicate an internship/co-op.')
    if full and internship: blocked.append('Internship title conflicts with selected full-time search.')
    if full and not internship: review.append('Confirm employment type from the posting; title alone is insufficient.')
    preferred_section=False
    for line in text.splitlines():
        if re.match(r'\s*(?:preferred|nice to have|bonus|desired)\b',line,re.I): preferred_section=True
        if re.match(r'\s*(?:required|minimum|must have|basic qualifications)\b',line,re.I): preferred_section=False
        if preferred_section: continue
        if re.search(r'\b(?:preferred|nice to have|bonus|desired|ideally)\b',line,re.I): continue
        for m in YEARS.finditer(line):
            n=int(m.group(1))
            # An isolated phrase is not proof of a hard minimum (sections may be preferred).
            hard=not SOFT.search(line) and not re.search(r'\bago\b',m.group(0),re.I)
            if entry and n>=3 and hard:
                # Several years of experience is incompatible with an early-career or internship search.
                blocked.append(f'Experience requirement ({m.group(0)}) conflicts with the selected {STAGE_NAME[pref.stage]} search.')
            elif pref.years is None: review.append(f'Confirm experience requirement: {m.group(0)}')
            elif pref.years<n:
                note=f'Experience gap: {m.group(0)}; you reported {pref.years:g} years. Confirm whether equivalent experience counts.'
                if re.search(r'\b(?:required|minimum|at least|must have)\b',line,re.I) and not SOFT.search(line): blocked.append(note)
                else: review.append(note)
    no=NO_SPONSOR.search(text)
    if no:
        if pref.sponsorship=='needed': blocked.append('Posting appears to restrict sponsorship: '+no.group(0))
        elif pref.sponsorship=='unknown': review.append('Confirm sponsorship policy: '+no.group(0))
    elif pref.sponsorship=='needed': review.append('Sponsorship not confirmed; ask employer.')
    if re.search(r'\b(?:graduat(?:e|ion|ing)|class of)\b.{0,35}\b20\d{2}\b',text,re.I): review.append('Check the stated graduation window against your dates.')
    if posting.snippet or not text.strip(): review.append('Incomplete job description; open the source before applying.')
    return {'eligibility':'conflict' if blocked else 'review' if review else 'no_known_conflict','conflicts':list(dict.fromkeys(blocked)), 'eligibility_notes':list(dict.fromkeys(review))[:8], 'incomplete':posting.snippet or not text.strip()}

def rank_key(row):
    return (row.get('eligibility')!='conflict', not row.get('incomplete',False), row.get('coverage') is not None, row.get('coverage') or 0, row.get('required_coverage') or 0)
