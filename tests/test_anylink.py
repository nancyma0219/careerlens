import json
import pytest
from anylink import read_link, LinkError

JD = 'We are looking for a Data Analyst. Responsibilities: build SQL reports and Tableau dashboards. Qualifications: ' + 'experience with Python. ' * 20

def page_with_ld(job):
    return f'<html><head><title>x</title><script type="application/ld+json">{json.dumps(job)}</script></head><body>menu</body></html>'

def test_schema_org_jobposting():
    job = {'@context': 'https://schema.org', '@type': 'JobPosting', 'title': 'Associate, Data &amp; Analytics',
           'hiringOrganization': {'@type': 'Organization', 'name': 'KPMG US'}, 'description': '<p>' + JD + '</p>',
           'jobLocation': [{'address': {'addressLocality': 'New York', 'addressRegion': 'NY', 'addressCountry': 'US'}},
                           {'address': {'addressLocality': 'Boston', 'addressRegion': 'MA'}}], 'datePosted': '2026-12-01'}
    p = read_link('https://www.kpmguscareers.com/jobdetail/?jobId=140357', fetch=lambda u, *a, **k: (200, page_with_ld({'@graph': [job]}), u))
    assert p.company == 'KPMG US' and p.title == 'Associate, Data & Analytics' and p.location == 'New York, NY; Boston, MA'
    assert 'Tableau' in p.text and p.source == 'web'

def test_workday_uses_posting_json():
    calls = []
    def fetch(u, *a, **k):
        calls.append(u)
        return 200, json.dumps({'jobPostingInfo': {'title': 'Data Analyst', 'location': 'McLean, VA', 'jobDescription': '<p>' + JD + '</p>'}}), u
    p = read_link('https://capitalone.wd12.myworkdayjobs.com/en-US/Capital_One/job/McLean-VA/Data-Analyst_R123', fetch=fetch)
    assert calls == ['https://capitalone.wd12.myworkdayjobs.com/wday/cxs/capitalone/Capital_One/job/McLean-VA/Data-Analyst_R123']
    assert p.title == 'Data Analyst' and p.source == 'workday' and 'SQL' in p.text

def test_login_sites_are_not_fetched_and_js_pages_explain():
    with pytest.raises(LinkError, match='LinkedIn'):
        read_link('https://www.linkedin.com/jobs/view/123', fetch=lambda *a, **k: pytest.fail('fetched'))
    with pytest.raises(LinkError, match='JavaScript'):
        read_link('https://careers.example.com/job/1', fetch=lambda u, *a, **k: (200, '<html><div id="app"></div></html>', u))

def test_plain_page_text_fallback():
    page = '<html><title>Data Analyst - Acme | Careers</title><nav>Home Jobs</nav><main>' + JD * 3 + '</main></html>'
    p = read_link('https://acme.example.com/jobs/7', fetch=lambda u, *a, **k: (200, page, u))
    assert p.title == 'Data Analyst' and 'Responsibilities' in p.text and 'Home Jobs' not in p.text

def test_private_addresses_are_refused():
    from anylink import default_fetch
    for url in ['https://localhost/job', 'https://127.0.0.1/job', 'https://169.254.169.254/latest', 'https://metadata.google.internal/']:
        with pytest.raises(LinkError): default_fetch(url)


def test_ports_schemes_and_blocked_sites_on_any_hop():
    from anylink import _check_url
    for url in ['https://example.com:8443/job', 'http://example.com/job', 'https://user:pw@example.com/job', 'https://www.linkedin.com/jobs/1']:
        with pytest.raises(LinkError): _check_url(url)


def test_link_reads_are_rate_limited():
    import app as web
    from fastapi import HTTPException
    web.LINK_READS.clear()
    for _ in range(12): web._limit_links('s1')
    with pytest.raises(HTTPException): web._limit_links('s1')
    web._limit_links('s2')  # other sessions unaffected
