from jobs import Boards, check_company

def fake_get(url):
    if 'greenhouse' in url and '/stripe/' in url:
        return 200, {'jobs': [{'id': 1, 'title': 'Data Analyst', 'location': {'name': 'New York, NY'}, 'absolute_url': 'https://x', 'content': 'SQL'}]}
    return 404, None

def test_known_board_unknown_name_and_big_employer():
    b = Boards(fake_get)
    ok = check_company(b, 'Stripe')
    assert ok['slug'] == 'stripe' and ok['provider'] == 'greenhouse' and ok['open_roles'] == 1
    meta = check_company(b, 'Meta')
    assert meta['provider'] is None and 'own careers site' in meta['hint']
    other = check_company(b, 'Tiny Startup Co')
    assert other['provider'] is None and 'job-board link' in other['hint']
