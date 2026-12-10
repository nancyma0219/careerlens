"""Read one job posting from any public link the user pastes.

Order: known board APIs (Greenhouse/Lever/Ashby, in jobs.py) -> Workday's posting JSON -> the
schema.org JobPosting data that most career sites embed for search engines -> the page's visible
text. Sites that need a login or forbid automated access (LinkedIn, Indeed, ...) are not fetched;
the user is asked to paste the description instead. Only the single page the user gave is read,
like a browser would, and only public internet addresses are allowed (no internal hosts).
"""
import hashlib, html, ipaddress, json, re, socket
from urllib.parse import urlsplit, urljoin
from jobs import Posting, html_to_text, MAX_TEXT

BLOCKED_SITES = {
    'linkedin.com': 'LinkedIn', 'indeed.com': 'Indeed', 'glassdoor.com': 'Glassdoor', 'joinhandshake.com': 'Handshake',
    'ziprecruiter.com': 'ZipRecruiter', 'wellfound.com': 'Wellfound', 'monster.com': 'Monster',
}
MAX_BYTES = 3_000_000
UA = 'Mozilla/5.0 (compatible; CareerLens-student-project/1.0; reads one job page on the user\'s request)'


class LinkError(ValueError):
    pass


def _public_host(host):
    if not host or host in ('localhost',) or host.endswith(('.internal', '.local', '.localhost')): return False
    try: infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except OSError: raise LinkError('That website could not be reached. Check the link, or paste the description.')
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global: return False
    return True


def _check_url(url):
    u = urlsplit(url)
    if u.scheme != 'https' or u.username or u.password or (u.port not in (None, 443)):
        raise LinkError('Only public https job pages (standard port) can be read.')
    if _site_block(u.hostname): raise LinkError(_site_block(u.hostname))
    if not _public_host(u.hostname): raise LinkError('Only public https job pages can be read.')
    return u


def default_fetch(url, method='GET', body=None):
    """GET/POST one public URL. Every redirect hop is re-checked (scheme, port, blocked sites, public IP);
    after connecting, the actual peer address is checked again (defeats DNS rebinding between the check and
    the request) and the body is streamed with a hard size cap. Returns (status, text, final_url)."""
    import httpx
    for _ in range(4):
        _check_url(url)
        with httpx.Client(timeout=12, follow_redirects=False, headers={'User-Agent': UA, 'Accept': 'text/html,application/json'}) as c:
            with c.stream(method, url, **({'json': body} if body is not None else {})) as r:
                stream = r.extensions.get('network_stream')
                peer = stream.get_extra_info('server_addr') if stream is not None else None
                if peer and not ipaddress.ip_address(peer[0]).is_global:
                    raise LinkError('Only public https job pages can be read.')
                if r.is_redirect and r.headers.get('location'):
                    url = urljoin(url, r.headers['location']); method = 'GET'; body = None; continue
                chunks, size = [], 0
                for chunk in r.iter_bytes():
                    size += len(chunk)
                    if size > MAX_BYTES: raise LinkError('That page is too large to read. Paste the description instead.')
                    chunks.append(chunk)
                return r.status_code, b''.join(chunks).decode(r.encoding or 'utf-8', 'replace'), url
    raise LinkError('Too many redirects. Paste the description instead.')


def _site_block(host):
    host = (host or '').lower()
    for domain, name in BLOCKED_SITES.items():
        if host == domain or host.endswith('.' + domain):
            return (f'{name} needs a login and doesn\'t allow automated reading. Open the job, copy the description, '
                    'and paste it in the box next to this one. (Tip: many jobs on ' + name + ' link to the company\'s own '
                    'page, which you can paste here instead.)')
    return ''


def _iter_jsonld(raw_html):
    for m in re.finditer(r'(?is)<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', raw_html):
        try: data = json.loads(html.unescape(m.group(1).strip()))
        except ValueError: continue
        stack = [data]
        while stack:
            x = stack.pop()
            if isinstance(x, list): stack.extend(x)
            elif isinstance(x, dict):
                t = x.get('@type')
                if t == 'JobPosting' or (isinstance(t, list) and 'JobPosting' in t): yield x
                if '@graph' in x: stack.append(x['@graph'])


def _ld_location(job):
    locs = job.get('jobLocation') or []
    locs = locs if isinstance(locs, list) else [locs]
    out = []
    for l in locs:
        a = (l or {}).get('address') or {}
        if isinstance(a, str): out.append(a); continue
        parts = [a.get('addressLocality'), a.get('addressRegion')]
        country = a.get('addressCountry'); country = country.get('name') if isinstance(country, dict) else country
        if country and str(country).upper() not in ('US', 'USA', 'UNITED STATES'): parts.append(country)
        s = ', '.join(p for p in parts if p)
        if s: out.append(s)
    if str(job.get('jobLocationType', '')).upper() == 'TELECOMMUTE': out.append('Remote')
    return '; '.join(dict.fromkeys(out))


def company_from_host(host):
    """kpmguscareers.com -> KPMG, careers.acme.com -> Acme, jobs.example.co.uk -> Example."""
    labels = [l for l in (host or '').lower().split('.') if l not in ('www', 'careers', 'career', 'jobs', 'job', 'apply', 'work', 'join')]
    if len(labels) >= 3 and labels[-2] in ('co', 'com', 'org', 'ac'): labels = labels[:-2]
    elif len(labels) >= 2: labels = labels[:-1]
    name = labels[-1] if labels else ''
    for _ in range(2):
        name = re.sub(r'(careers?|jobs?|hiring|talent|recruiting)$', '', name)
        name = re.sub(r'^(careers?|jobs?|join|work(at|with)?)', '', name)
        name = re.sub(r'(us|usa|global|group|inc)$', '', name) if len(name) > 5 else name
    name = name.strip('-')
    if not name: return host or ''
    return name.upper() if len(name) <= 4 else name.replace('-', ' ').title()


def _site_name(page):
    m = re.search(r'(?is)<meta[^>]+property=["\']og:site_name["\'][^>]+content=["\']([^"\']{2,60})', page or '')
    return html.unescape(m.group(1)).strip() if m else ''


def _posting(source, url, company, title, location, text, updated=''):
    text = (text or '').strip()
    host = urlsplit(url).hostname or ''
    return Posting(id=f'{source}:{hashlib.sha1(url.encode()).hexdigest()[:12]}', source=source, board=host, company=(company or company_from_host(host)).strip()[:80],
                   title=(title or 'Job posting').strip()[:200], location=(location or '').strip()[:200], url=url, updated=str(updated or '')[:25],
                   text=text[:MAX_TEXT], snippet=len(text) > MAX_TEXT)


WORKDAY = re.compile(r'^(?P<tenant>[\w-]+)\.wd\d+\.myworkdayjobs\.com$', re.I)


def _workday(url, fetch):
    u = urlsplit(url)
    m = WORKDAY.match(u.hostname or '')
    if not m: return None
    parts = [p for p in u.path.split('/') if p]
    if parts and re.fullmatch(r'[a-z]{2}-[A-Z]{2}', parts[0]): parts = parts[1:]
    if len(parts) < 3 or 'job' not in parts: raise LinkError('Open a single job on this Workday site and paste that link.')
    site, rest = parts[0], '/'.join(parts[parts.index('job'):])
    status, body, _ = fetch(f'https://{u.hostname}/wday/cxs/{m["tenant"]}/{site}/{rest}')
    if status != 200: raise LinkError('Workday did not return this job (it may be closed). Paste the description instead.')
    info = (json.loads(body) or {}).get('jobPostingInfo') or {}
    company = ((json.loads(body) or {}).get('hiringOrganization') or {}).get('name') or m['tenant'].replace('-', ' ').title()
    return _posting('workday', url, company, info.get('title'), info.get('location'), html_to_text(info.get('jobDescription', '')),
                    info.get('startDate') or info.get('postedOn'))


def read_link(url, fetch=default_fetch):
    url = (url or '').strip()
    u = urlsplit(url)
    if u.scheme not in ('http', 'https') or not u.hostname: raise LinkError('That doesn\'t look like a web link.')
    if u.scheme == 'http': url = 'https' + url[4:]
    blocked = _site_block(u.hostname)
    if blocked: raise LinkError(blocked)
    wd = _workday(url, fetch)
    if wd: return wd
    status, page, final = fetch(url)
    if status in (401, 403): raise LinkError('This site blocked automated reading. Copy the job description and paste it instead.')
    if status != 200: raise LinkError(f'The page answered with an error ({status}). The job may be closed; paste the description instead.')
    for job in _iter_jsonld(page):
        org = job.get('hiringOrganization') or {}
        org = (org.get('name') if isinstance(org, dict) else org) or _site_name(page)
        text = html_to_text(job.get('description', ''))
        if len(text) >= 200:
            extra = []
            for key in ('qualifications', 'responsibilities', 'skills', 'experienceRequirements', 'educationRequirements'):
                v = job.get(key)
                if isinstance(v, str) and v.strip(): extra.append(html_to_text(v))
            return _posting('web', final, org, html.unescape(job.get('title', '')), _ld_location(job), '\n'.join([text, *extra]), job.get('datePosted'))
    # No structured data: use the visible text if the page clearly is a job description.
    title = re.search(r'(?is)<title[^>]*>(.*?)</title>', page)
    body = re.sub(r'(?is)<(nav|header|footer|form|noscript)\b.*?</\1>', ' ', page)
    text = html_to_text(body)
    jobby = len(re.findall(r'(?i)\b(responsibilit|qualification|requirement|experience|you will|we are looking|about the role)', text))
    if len(text) >= 800 and jobby >= 3:
        return _posting('web', final, _site_name(page), html.unescape(title.group(1)).split('|')[0].split(' - ')[0] if title else '', '', text)
    raise LinkError('This page loads the job with JavaScript, so it can\'t be read from the link. Copy the job description '
                    'from the page and paste it in the box next to this one.')
