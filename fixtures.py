"""Explicit fictional market. Never silently substitute fixtures for live search."""
import json, copy
from pathlib import Path
from urllib.parse import urlsplit
from jobs import ENDPOINTS
ROOT=Path(__file__).parent

def load_market(name='market_a'):
    if name not in ('market_a','market_b'): raise ValueError('Unknown fictional market.')
    return json.loads((ROOT/'evals'/f'{name}.json').read_text())

def make_get(market):
    market=copy.deepcopy(market)
    for board in market['boards'].values():
        for j in (board if isinstance(board,list) else board.get('jobs',[])):
            j['_careerlens_fixture']=True
            for key in ('absolute_url','hostedUrl','jobUrl'):
                if key in j: j[key]=''
    lookup={ENDPOINTS[provider].format(board=board):data for key,data in market['boards'].items() for provider,board in [key.split('/')]}
    def get(url):
        return (200,lookup[url]) if url in lookup else (404,None)
    return get
