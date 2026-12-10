"""Where a candidate wants to work, and whether a posting's location string fits.

Postings write locations many ways ("New York, NY", "NYC", "Hybrid - New York, NY",
"Chicago, US Remote, SF, NYC, Seattle", "Remote - US", "London, UK"). Instead of substring
matching we read every place a posting mentions and accept it when ANY of them fits,
because a multi-location posting can be done from any of its listed places.
"""
import re
from typing import Literal
from pydantic import BaseModel, Field

STATES = {
    'AL': 'alabama', 'AK': 'alaska', 'AZ': 'arizona', 'AR': 'arkansas', 'CA': 'california', 'CO': 'colorado',
    'CT': 'connecticut', 'DE': 'delaware', 'DC': 'district of columbia', 'FL': 'florida', 'GA': 'georgia',
    'HI': 'hawaii', 'ID': 'idaho', 'IL': 'illinois', 'IN': 'indiana', 'IA': 'iowa', 'KS': 'kansas',
    'KY': 'kentucky', 'LA': 'louisiana', 'ME': 'maine', 'MD': 'maryland', 'MA': 'massachusetts',
    'MI': 'michigan', 'MN': 'minnesota', 'MS': 'mississippi', 'MO': 'missouri', 'MT': 'montana',
    'NE': 'nebraska', 'NV': 'nevada', 'NH': 'new hampshire', 'NJ': 'new jersey', 'NM': 'new mexico',
    'NY': 'new york', 'NC': 'north carolina', 'ND': 'north dakota', 'OH': 'ohio', 'OK': 'oklahoma',
    'OR': 'oregon', 'PA': 'pennsylvania', 'RI': 'rhode island', 'SC': 'south carolina', 'SD': 'south dakota',
    'TN': 'tennessee', 'TX': 'texas', 'UT': 'utah', 'VT': 'vermont', 'VA': 'virginia', 'WA': 'washington',
    'WV': 'west virginia', 'WI': 'wisconsin', 'WY': 'wyoming'}
STATE_BY_NAME = {v: k for k, v in STATES.items()}

# metro -> (state, aliases). Aliases are matched as whole words, longest first.
METROS = {
    'new york': ('NY', ['new york city', 'new york', 'nyc', 'manhattan', 'brooklyn', 'queens', 'bronx', 'jersey city', 'hoboken']),
    'san francisco bay area': ('CA', ['san francisco bay area', 'bay area', 'san francisco', 'south san francisco', 'sf', 'oakland',
                                      'palo alto', 'menlo park', 'mountain view', 'sunnyvale', 'san jose', 'redwood city', 'san mateo', 'cupertino', 'santa clara', 'foster city']),
    'los angeles': ('CA', ['los angeles', 'la', 'santa monica', 'culver city', 'pasadena', 'irvine']),
    'san diego': ('CA', ['san diego']),
    'seattle': ('WA', ['seattle', 'bellevue', 'redmond', 'kirkland']),
    'boston': ('MA', ['boston', 'cambridge', 'somerville']),
    'chicago': ('IL', ['chicago']),
    'austin': ('TX', ['austin']),
    'dallas': ('TX', ['dallas', 'fort worth', 'plano']),
    'houston': ('TX', ['houston']),
    'washington dc': ('DC', ['washington dc', 'washington, dc', 'washington d.c.', 'dc', 'arlington', 'reston', 'mclean', 'bethesda']),
    'atlanta': ('GA', ['atlanta']),
    'denver': ('CO', ['denver', 'boulder']),
    'miami': ('FL', ['miami']),
    'philadelphia': ('PA', ['philadelphia']),
    'pittsburgh': ('PA', ['pittsburgh']),
    'salt lake city': ('UT', ['salt lake city', 'lehi']),
    'portland': ('OR', ['portland']),
    'phoenix': ('AZ', ['phoenix', 'scottsdale', 'tempe']),
    'minneapolis': ('MN', ['minneapolis']),
    'detroit': ('MI', ['detroit']),
    'raleigh': ('NC', ['raleigh', 'durham', 'research triangle']),
}
US_TOKENS = ['united states', 'usa', 'u.s.', 'us', 'north america', 'amer']
NON_US = ['canada', 'toronto', 'vancouver', 'montreal', 'united kingdom', 'uk', 'london', 'england', 'ireland', 'dublin',
          'germany', 'berlin', 'munich', 'france', 'paris', 'netherlands', 'amsterdam', 'spain', 'madrid', 'barcelona',
          'portugal', 'lisbon', 'poland', 'warsaw', 'switzerland', 'zurich', 'sweden', 'stockholm', 'denmark', 'copenhagen',
          'israel', 'tel aviv', 'india', 'bangalore', 'bengaluru', 'hyderabad', 'pune', 'singapore', 'japan', 'tokyo',
          'australia', 'sydney', 'melbourne', 'brazil', 'sao paulo', 'mexico', 'mexico city', 'emea', 'apac', 'latam', 'europe']
REMOTE = ['remote', 'anywhere', 'distributed', 'work from home', 'wfh']


def _has(text, term):
    return re.search(r'(?<![\w.])' + re.escape(term) + r'(?![\w])', text) is not None


def read_places(raw):
    """Everything a posting's location string says: metros, states, US/non-US, remote."""
    text = (raw or '').casefold()
    metros = {m for m, (_, aliases) in METROS.items() if any(_has(text, a) for a in aliases)}
    states = {code for name, code in STATE_BY_NAME.items() if _has(text, name)}
    # Two-letter codes only when written in capitals ("New York, NY"), so "in", "or", "me" never match.
    states |= {c for c in re.findall(r'(?<![A-Za-z])([A-Z]{2})(?![A-Za-z])', raw or '') if c in STATES}
    states |= {METROS[m][0] for m in metros}
    if 'DC' in states and not re.search(r'washington state|,\s*wa\b', text): states.discard('WA')  # "Washington, DC"

    non_us = any(_has(text, t) for t in NON_US)
    us = bool(states) or any(_has(text, t) for t in US_TOKENS)
    remote = any(_has(text, t) for t in REMOTE)
    return {'metros': metros, 'states': states, 'us': us, 'non_us': non_us and not us, 'remote': remote}


def resolve_metro(value):
    v = (value or '').strip().casefold()
    for m, (_, aliases) in METROS.items():
        if v == m or v in aliases: return m
    return None


def resolve_state(value):
    v = (value or '').strip()
    if v.upper() in STATES: return v.upper()
    return STATE_BY_NAME.get(v.casefold())


class Where(BaseModel):
    """scope: city (a metro area), state, country (United States), remote (remote only), any."""
    scope: Literal['city', 'state', 'country', 'remote', 'any'] = 'any'
    value: str = Field(default='', max_length=80)
    remote: bool = False  # also accept remote roles (US or unspecified) in addition to the place

    def describe(self):
        base = {'city': f'{self.value} area', 'state': self.value, 'country': 'anywhere in the United States',
                'remote': 'remote roles only', 'any': 'any location'}[self.scope]
        return base + (' or remote (US)' if self.remote and self.scope in ('city', 'state', 'country') else '')

    def query_text(self):
        """A short place name for APIs that take free-text locations."""
        return self.value if self.scope in ('city', 'state') else ('United States' if self.scope == 'country' else '')


def from_text(text):
    """Legacy free-text location ("New York", "NY", "Remote") to a Where."""
    t = (text or '').strip()
    if not t: return Where()
    m = re.match(r'^(.+?),\s*([A-Za-z]{2})$', t)
    if m and m.group(2).upper() in STATES: t = m.group(1).strip()  # "New York, NY" is a city search
    if t.casefold() in REMOTE: return Where(scope='remote')
    if t.casefold() in ('us', 'usa', 'united states'): return Where(scope='country')
    if resolve_metro(t): return Where(scope='city', value=t)
    if resolve_state(t): return Where(scope='state', value=t)
    return Where(scope='city', value=t)


def location_ok(raw, where):
    if isinstance(where, str):
        parts = [p for p in re.split(r';|\|| or ', where) if p.strip()]
        if len(parts) > 1: return any(location_ok(raw, from_text(p)) for p in parts)  # "New York; Boston, MA"
        where = from_text(where)
    if where.scope == 'any': return True
    p = read_places(raw)
    remote_ok = p['remote'] and not p['non_us']
    if where.scope == 'remote': return remote_ok
    if where.remote and remote_ok: return True
    if where.scope == 'country': return p['us']
    if where.scope == 'state':
        code = resolve_state(where.value)
        return bool(code and code in p['states'])
    metro = resolve_metro(where.value)
    if metro: return metro in p['metros']
    return _has((raw or '').casefold(), where.value.strip().casefold())  # an unlisted city: whole-word match
