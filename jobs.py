"""Read-only connectors for public job boards (Greenhouse, Lever, Ashby).

All three expose unauthenticated JSON feeds that power companies' own career pages.
No API key is needed. Nothing here submits applications.
"""
import html, json, re, time, threading
from location import Where, location_ok, from_text
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Literal
from pydantic import BaseModel

ROOT = Path(__file__).parent
ENDPOINTS = {
    'greenhouse': 'https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true',
    'lever': 'https://api.lever.co/v0/postings/{board}?mode=json',
    'ashby': 'https://api.ashbyhq.com/posting-api/job-board/{board}',
}
PROVIDERS = tuple(ENDPOINTS)
CACHE_TTL = 600
MAX_TEXT = 12000


class Posting(BaseModel):
    id: str
    source: Literal['greenhouse', 'lever', 'ashby', 'adzuna', 'pasted', 'workday', 'web']
    board: str
    company: str
    title: str
    location: str = ''
    department: str = ''
    url: str = ''
    updated: str = ''
    text: str = ''
    fictional: bool = False
    snippet: bool = False  # True when the source only gives a truncated description (Adzuna)

    def brief(self):
        return {'id': self.id, 'company': self.company, 'title': self.title, 'location': self.location,
                'department': self.department, 'updated': self.updated[:10], 'url': self.url, 'source': self.source,
                'snippet': self.snippet, 'fictional': self.fictional}


class BoardResult(BaseModel):
    company: str
    provider: str | None = None
    postings: list[Posting] = []
    error: str = ''


def load_directory():
    try: return json.loads((ROOT / 'samples/companies.json').read_text())['companies']
    except (OSError, ValueError, KeyError): return []


def company_name(board):
    for c in load_directory():
        if c['slug'].casefold() == board.casefold(): return c['name']
    return board.replace('-', ' ').title()


def html_to_text(raw):
    if not raw: return ''
    text = html.unescape(html.unescape(raw))  # Greenhouse returns escaped HTML.
    text = re.sub(r'(?is)<(script|style).*?</\1>', ' ', text)
    text = re.sub(r'(?i)<li[^>]*>', '\n- ', text)
    text = re.sub(r'(?i)<br\s*/?>|</(p|div|li|ul|ol|h[1-6])>', '\n', text)
    text = re.sub(r'<[^>]+>', ' ', text)
    text = re.sub(r'[ \t\xa0]+', ' ', text)
    text = re.sub(r'\n\s*\n+', '\n', text)
    return text.strip()


def _iso(value):
    if isinstance(value, (int, float)) and value > 0:
        return datetime.fromtimestamp(value / 1000, tz=timezone.utc).isoformat()
    return str(value or '')


def normalize(provider, board, data):
    if provider=='lever' and not isinstance(data,list): raise ValueError('Expected Lever postings list')
    if provider!='lever' and (not isinstance(data,dict) or not isinstance(data.get('jobs'),list)): raise ValueError('Expected job board list')
    name = company_name(board); out = []
    if provider == 'greenhouse':
        for j in data.get('jobs', []):
            depts = j.get('departments') or []
            out.append(Posting(id=f'greenhouse:{board}:{j["id"]}', source='greenhouse', fictional=bool(j.get('_careerlens_fixture')), board=board, company=name,
                               title=j.get('title', ''), location=(j.get('location') or {}).get('name', ''),
                               department=(depts[0].get('name', '') if depts else ''), url=j.get('absolute_url', ''),
                               updated=j.get('updated_at', ''), text=html_to_text(j.get('content', ''))[:MAX_TEXT], snippet=len(html_to_text(j.get('content','')))>MAX_TEXT))
    elif provider == 'lever':
        for j in data if isinstance(data, list) else []:
            cat = j.get('categories') or {}
            parts = [j.get('descriptionPlain') or html_to_text(j.get('description', ''))]
            for section in j.get('lists') or []:
                parts.append(section.get('text', '') + '\n' + html_to_text(section.get('content', '')))
            parts.append(j.get('additionalPlain') or '')
            out.append(Posting(id=f'lever:{board}:{j["id"]}', source='lever', fictional=bool(j.get('_careerlens_fixture')), board=board, company=name,
                               title=j.get('text', ''), location=cat.get('location', '') or '', department=cat.get('team', '') or '',
                               url=j.get('hostedUrl', ''), updated=_iso(j.get('createdAt')), text='\n'.join(p for p in parts if p)[:MAX_TEXT], snippet=len('\n'.join(p for p in parts if p))>MAX_TEXT))
    elif provider == 'ashby':
        for j in data.get('jobs', []):
            if j.get('isListed') is False: continue
            location = j.get('location', '') or ''
            if j.get('isRemote') and 'remote' not in location.lower(): location = (location + ' (Remote)').strip()
            out.append(Posting(id=f'ashby:{board}:{j["id"]}', source='ashby', fictional=bool(j.get('_careerlens_fixture')), board=board, company=name,
                               title=j.get('title', ''), location=location, department=j.get('department', '') or '',
                               url=j.get('jobUrl', ''), updated=j.get('publishedAt', '') or '',
                               text=(j.get('descriptionPlain') or html_to_text(j.get('descriptionHtml', '')))[:MAX_TEXT], snippet=len(j.get('descriptionPlain') or html_to_text(j.get('descriptionHtml','')))>MAX_TEXT))
    return out


def default_get(url):
    import httpx
    r = httpx.get(url, timeout=10, follow_redirects=True, headers={'User-Agent': 'CareerLens-student-project/1.0'})
    return r.status_code, (r.json() if r.status_code == 200 else None)


class Boards:
    """Fetches boards with a short cache. `get` is injectable so tests never touch the network."""
    def __init__(self, get: Callable = default_get):
        self.get = get; self.cache = {}; self.lock = threading.Lock()

    def fetch(self, company, stop=None):
        if stop and stop(): return BoardResult(company=company,error='Search stopped')
        board = slug(company)
        if not board: return BoardResult(company=company, error='Empty company name.')
        with self.lock:
            if len(self.cache)>512: self.cache={k:v for k,v in self.cache.items() if time.time()-v[0]<CACHE_TTL}; self.cache=dict(list(self.cache.items())[-256:])
            hit = self.cache.get(board)
            if hit and time.time() - hit[0] < CACHE_TTL: return hit[1]
        hint = next((c.get('provider') for c in load_directory() if c['slug'] == board), None)
        order = [hint] + [p for p in PROVIDERS if p != hint] if hint in PROVIDERS else list(PROVIDERS)
        errors = []; empty_on = None
        for provider in order:
            if stop and stop(): return BoardResult(company=board,error='Search stopped')
            try:
                status, data = self.get(ENDPOINTS[provider].format(board=board))
            except Exception as e:  # network errors are reported, not raised
                errors.append(f'{provider}: {type(e).__name__}'); continue
            if status == 200 and data is not None:
                try: postings = normalize(provider, board, data)
                except Exception as e:
                    errors.append(f'{provider}: unexpected format ({type(e).__name__})'); continue
                if postings:
                    result = BoardResult(company=board, provider=provider, postings=postings)
                    with self.lock: self.cache[board] = (time.time(), result)
                    return result
                # Some providers answer 200 with an empty list for unknown names; keep looking.
                empty_on = empty_on or provider; errors.append(f'{provider}: no open roles')
            else: errors.append(f'{provider}: HTTP {status}')
        if empty_on and empty_on==hint: result = BoardResult(company=board, provider=empty_on, error='Known directory board lists no open roles.')
        else: result = BoardResult(company=board, error='No public board found (' + '; '.join(errors) + ')')
        if not any('Error' in e or 'Timeout' in e for e in errors):  # cache definite answers, not network hiccups
            with self.lock: self.cache[board] = (time.time(), result)
        return result

    def fetch_many(self, companies, stop=None):
        companies = list(dict.fromkeys(slug(c) for c in companies if slug(c)))[:15]
        with ThreadPoolExecutor(max_workers=8) as pool:  # parallel fan-out across boards
            return list(pool.map(lambda c:self.fetch(c,stop), companies))


def slug(company):
    company = (company or '').strip()
    parsed = parse_job_url(company)
    if parsed: return parsed[1]
    m = re.search(r'(?:greenhouse\.io|lever\.co|ashbyhq\.com)/([^/?#]+)', company)
    if m and re.fullmatch(r'[a-zA-Z0-9_-]+',m.group(1)): return m.group(1).casefold()
    return re.sub(r'[^a-z0-9-]', '', company.casefold().replace(' ', ''))


def parse_job_url(url):
    from urllib.parse import urlsplit, parse_qs
    try: u=urlsplit(url or '')
    except ValueError: return None
    if u.scheme!='https' or u.username or u.password: return None
    host=u.hostname or ''
    patterns={'boards.greenhouse.io':('greenhouse',r'/([a-zA-Z0-9_-]+)/jobs/(\d+)/?'), 'job-boards.greenhouse.io':('greenhouse',r'/([a-zA-Z0-9_-]+)/jobs/(\d+)/?'), 'jobs.lever.co':('lever',r'/([a-zA-Z0-9_-]+)/([0-9a-fA-F-]{36})/?'), 'jobs.ashbyhq.com':('ashby',r'/([a-zA-Z0-9_-]+)/([0-9a-fA-F-]{36})/?')}
    if host in ('boards.greenhouse.io','job-boards.greenhouse.io') and u.path=='/embed/job_app':
        q=parse_qs(u.query); board=q.get('for',[''])[0]; native=q.get('token',[''])[0]
        if re.fullmatch(r'[a-zA-Z0-9_-]+',board) and native.isdigit(): return 'greenhouse',board.casefold(),native
    if host in patterns:
        provider, pattern=patterns[host]; m=re.fullmatch(pattern,u.path)
        if m: return provider,m.group(1).casefold(),m.group(2)
    return None


def _where_text(location):
    return location.query_text() if isinstance(location, Where) else (location or '')


def matches(p: Posting, keywords, location):
    """Title keywords (any-of) and location. `location` is a location.Where or legacy text."""
    title = f'{p.title} {p.department}'.casefold()
    if keywords and not any(k.casefold().strip() in title for k in keywords if k.strip()): return False
    if isinstance(location, str) and not location.strip(): return True
    return location_ok(p.location, location)


def search(boards: Boards, companies, keywords=(), location='', limit=25, relevance=None,stop=None):
    results = boards.fetch_many(companies,stop); found = []; seen = set()
    for r in results:
        for p in r.postings:
            if p.id not in seen and matches(p, keywords, location):
                seen.add(p.id); found.append(p)
    found.sort(key=lambda p: p.updated, reverse=True)
    if relevance: found.sort(key=relevance,reverse=True)
    report = [{'company': r.company, 'provider': r.provider, 'open_roles': len(r.postings), 'error': r.error} for r in results]
    return found[:limit], report, len(found)


def fetch_url(boards: Boards, url):
    """Resolve one public job URL to a posting (used for 'paste a link')."""
    parsed = parse_job_url(url)
    if not parsed:
        from anylink import read_link  # any other career site: Workday JSON, schema.org JobPosting, or page text
        return read_link(url)
    provider, board, native = parsed
    result = boards.fetch(board)
    for p in result.postings:
        if p.id == f'{provider}:{board}:{native}': return p
    raise ValueError('Posting not found on the public board; it may be closed. Paste the description instead.')


# ---------------------------------------------------------------------------
# Broad search. LinkedIn and Indeed offer no public job-search API and their terms forbid
# scraping, so "whole market" means: (1) sweep every verified company board in the directory
# at once (no key, full descriptions) and (2) Adzuna, an Indeed-style aggregator covering any
# employer, when ADZUNA_APP_ID/ADZUNA_APP_KEY are set (descriptions are truncated: flagged).
import os
from urllib.parse import urlencode

ADZUNA = 'https://api.adzuna.com/v1/api/jobs/us/search/{page}'
SWEEP_WORKERS = 12


def adzuna_enabled():
    return bool(os.getenv('ADZUNA_APP_ID') and os.getenv('ADZUNA_APP_KEY'))


def normalize_adzuna(data):
    out = []
    for j in (data or {}).get('results', []):
        company = (j.get('company') or {}).get('display_name', '') or 'Unknown employer'
        out.append(Posting(id=f'adzuna:{slug(company) or "employer"}:{j["id"]}', source='adzuna', board=slug(company), company=company,
                           title=html_to_text(j.get('title', '')), location=(j.get('location') or {}).get('display_name', ''),
                           url=j.get('redirect_url', ''), updated=j.get('created', '') or '', text=html_to_text(j.get('description', '')),
                           snippet=True))
    return out


def sweep_board(get, company, keywords, location, stop=None):
    """Fetch one board and keep only matching postings (nothing else is held in memory)."""
    board = slug(company); hint = next((c.get('provider') for c in load_directory() if c['slug'] == board), None)
    order = [hint] + [p for p in PROVIDERS if p != hint] if hint in PROVIDERS else list(PROVIDERS)
    for provider in order:
        if stop and stop():return [],0,False
        try: status, data = get(ENDPOINTS[provider].format(board=board))
        except Exception: continue
        if status == 200 and data is not None:
            try: postings = normalize(provider, board, data)
            except Exception: continue
            if postings or provider==hint: return [p for p in postings if matches(p, keywords, location)], len(postings), True
    return [], 0, False


def search_market(get, keywords=(), location='', sectors=(), limit=25, relevance=None,stop=None):
    """Parallel sweep of the directory's boards plus Adzuna. Returns (postings, report, total)."""
    keywords = [k for k in keywords if k.strip()][:12]
    wanted = {s.casefold() for s in sectors or []}
    companies = [c['slug'] for c in load_directory() if not wanted or wanted & {s.casefold() for s in c['sectors']}]
    jobs = [('board', c) for c in companies]
    if adzuna_enabled():
        for k in keywords[:5] or ['']:
            for page in (1, 2):
                q = {'app_id': os.environ['ADZUNA_APP_ID'], 'app_key': os.environ['ADZUNA_APP_KEY'], 'results_per_page': 50,
                     'what': k, 'where': _where_text(location), 'content-type': 'application/json'}
                jobs.append(('adzuna', ADZUNA.format(page=page) + '?' + urlencode({a: b for a, b in q.items() if b != ''})))
    def run(job):
        kind, target = job
        if stop and stop():return kind,[],0,'Search stopped'
        try:
            if kind == 'board':
                found, n, ok = sweep_board(get, target, keywords, location,stop); return kind, found, n, '' if ok else 'Board unavailable'
            status, data = get(target)
            if status != 200: return kind, [], 0, f'HTTP {status}'
            return kind, normalize_adzuna(data), 0, ''
        except Exception as e:
            return kind, [], 0, type(e).__name__
    with ThreadPoolExecutor(max_workers=SWEEP_WORKERS) as pool:  # parallel fan-out
        results = list(pool.map(run, jobs))
    found, seen = [], set()
    report = {'boards': {'source': 'company boards', 'boards_searched': len(companies), 'boards_answered': 0, 'roles_scanned': 0, 'matches': 0},
              'adzuna': {'source': 'adzuna', 'matches': 0, 'errors': [], 'successful_requests':0} if adzuna_enabled() else
                        {'source': 'adzuna', 'skipped': 'set ADZUNA_APP_ID and ADZUNA_APP_KEY to search any employer'}}
    for kind, postings, scanned, err in results:
        r = report['boards' if kind == 'board' else 'adzuna']
        if kind == 'board':
            r['roles_scanned'] += scanned
            r['boards_answered'] += not bool(err)
        elif err: r['errors'].append(err)
        else: r['successful_requests']+=1
        for p in postings:
            if not matches(p,keywords,location): continue
            key = p.id
            if key in seen: continue
            if kind=='adzuna' and any(q.company.casefold()==p.company.casefold() and q.title.casefold()==p.title.casefold() and q.location.casefold()==p.location.casefold() for q in found): continue
            seen.add(key); found.append(p); r['matches'] = r.get('matches', 0) + 1
    found.sort(key=lambda p: p.updated, reverse=True)
    found.sort(key=lambda p: p.snippet)  # full descriptions first: screening needs them
    if relevance: found.sort(key=relevance,reverse=True)
    return found[:limit], list(report.values()), len(found)


# ---------------------------------------------------------------------------
# Company discovery: ask the aggregator WHO is hiring for this role, then find those
# employers' own public boards so screening sees full descriptions, not snippets.
ADZUNA_TOP = 'https://api.adzuna.com/v1/api/jobs/us/top_companies'
SUFFIXES = {'inc', 'llc', 'ltd', 'co', 'corp', 'corporation', 'company', 'group', 'holdings', 'technologies',
            'technology', 'labs', 'lp', 'llp', 'plc', 'the', 'usa', 'us', 'na'}


def name_variants(name):
    words = [w for w in re.split(r'[^a-z0-9]+', (name or '').casefold()) if w]
    core = [w for w in words if w not in SUFFIXES] or words
    out = [''.join(core), '-'.join(core), ''.join(words)]
    return [v for v in dict.fromkeys(out) if len(v) >= 2][:3]


def resolve_company(boards: Boards, name,stop=None):
    for v in name_variants(name):
        r = boards.fetch(v,stop)
        if r.provider and r.postings: return r
    return None


# Large employers that publish jobs only on their own careers site or Workday, which has no public search API we may use.
OWN_SITE = {'meta', 'facebook', 'google', 'alphabet', 'amazon', 'aws', 'apple', 'microsoft', 'netflix', 'jpmorgan', 'jpmorganchase',
            'jpmorgan chase', 'jp morgan', 'chase', 'capital one', 'capitalone', 'goldman sachs', 'goldmansachs', 'morgan stanley',
            'morganstanley', 'bank of america', 'citi', 'citigroup', 'citibank', 'wells fargo', 'blackrock', 'ibm', 'oracle', 'salesforce',
            'adobe', 'nvidia', 'intel', 'tesla', 'deloitte', 'pwc', 'ey', 'kpmg', 'accenture', 'mckinsey', 'bcg', 'bain', 'uber',
            'walmart', 'tiktok', 'bytedance', 'american express', 'amex', 'visa', 'mastercard', 'paypal', 'bloomberg', 'linkedin',
            'disney', 'nike', 'pfizer', 'johnson & johnson', 'ups', 'fedex', 'verizon', 'at&t', 'comcast', 'two sigma', 'citadel',
            'jane street', 'de shaw', 'd. e. shaw', 'snap'}


def check_company(boards: 'Boards', name, stop=None):
    """Find a company's public board. Directory names first, then slug variants; explain when there is none."""
    raw = (name or '').strip()
    key = raw.casefold()
    for c in load_directory():
        if key in (c['slug'].casefold(), c['name'].casefold()):
            r = boards.fetch(c['slug'], stop)
            if r.provider: return {'name': c['name'], 'slug': c['slug'], 'provider': r.provider, 'open_roles': len(r.postings)}
    r = resolve_company(boards, raw, stop) if raw else None
    if r: return {'name': company_name(r.company), 'slug': r.company, 'provider': r.provider, 'open_roles': len(r.postings)}
    if key.replace('.', '') in OWN_SITE or key in OWN_SITE:
        hint = 'posts jobs on its own careers site, which can\'t be searched here. Open a job there and paste its link into "Already have a job in mind?".'
    else:
        hint = 'has no public Greenhouse, Lever or Ashby board under this name. Try the name in its job-board link, or paste a posting instead.'
    return {'name': raw, 'slug': None, 'provider': None, 'open_roles': 0, 'hint': hint}


def discover_companies(boards: Boards, keywords=(), location='', limit=20,stop=None):
    """Returns (found, report). Needs Adzuna keys; otherwise reports that it was skipped."""
    if not adzuna_enabled():
        return [], {'skipped': 'Company discovery needs ADZUNA_APP_ID and ADZUNA_APP_KEY.'}
    keywords = [k for k in keywords if k.strip()][:3] or ['']
    auth = {'app_id': os.environ['ADZUNA_APP_ID'], 'app_key': os.environ['ADZUNA_APP_KEY'], 'content-type': 'application/json'}
    urls = []
    for k in keywords:
        q = {**auth, 'what': k, 'where': _where_text(location)}
        urls.append(('top', ADZUNA_TOP + '?' + urlencode({a: b for a, b in q.items() if b != ''})))
        urls.append(('search', ADZUNA.format(page=1) + '?' + urlencode({a: b for a, b in {**q, 'results_per_page': 50}.items() if b != ''})))
    counts, errors = {}, []
    def get(job):
        kind, url = job
        if stop and stop():return kind,0,'Search stopped'
        try: return kind, *boards.get(url)
        except Exception as e: return kind, 0, type(e).__name__
    with ThreadPoolExecutor(max_workers=6) as pool:
        for kind, status, data in pool.map(get, urls):
            if status != 200 or not isinstance(data, dict): errors.append(f'{kind}: {status if status else data}'); continue
            if kind == 'top':
                for row in data.get('leaderboard', []) or []:
                    name = row.get('canonical_name') or row.get('display_name') or ''
                    if name: counts[name] = counts.get(name, 0) + int(row.get('count') or 1)
            else:
                for j in data.get('results', []) or []:
                    name = (j.get('company') or {}).get('display_name', '')
                    if name: counts[name] = counts.get(name, 0) + 1
    names = sorted(counts, key=counts.get, reverse=True)[:limit]
    with ThreadPoolExecutor(max_workers=8) as pool:  # parallel fan-out over candidate employers
        resolved = list(pool.map(lambda n: (n, resolve_company(boards, n,stop)), names))
    found = [{'name': n, 'slug': r.company, 'provider': r.provider, 'open_roles': len(r.postings), 'aggregator_listings': counts[n]}
             for n, r in resolved if r]
    report = {'employers_seen': len(counts), 'checked': len(names), 'with_public_board': len(found),
              'without_public_board': [n for n, r in resolved if not r][:10], 'errors': errors}
    return found, report
