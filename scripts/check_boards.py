"""Check every company in samples/companies.json against the live public job boards.

Run locally (needs internet):  uv run python scripts/check_boards.py
Add --fix to rewrite the directory with the provider that actually answered and drop
companies with no public board.
"""
import argparse, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from jobs import Boards

def main():
    p = argparse.ArgumentParser(); p.add_argument('--fix', action='store_true'); args = p.parse_args()
    path = ROOT / 'samples/companies.json'; data = json.loads(path.read_text()); boards = Boards(); keep = []
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(8) as pool: results = list(pool.map(lambda c: boards.fetch(c['slug']), data['companies']))
    for c, r in zip(data['companies'], results):
        ok = r.provider is not None
        print(f"{'OK ' if ok else 'BAD'} {c['slug']:<14} provider={r.provider or '-':<10} roles={len(r.postings):<4} {r.error}")
        if ok: keep.append({**c, 'provider': r.provider})
    print(f'{len(keep)}/{len(data["companies"])} boards answered.')
    if args.fix:
        data['companies'] = keep; data['note'] = 'Directory of public job boards the agent may choose from. Verified with scripts/check_boards.py.'
        path.write_text(json.dumps(data, indent=2) + '\n'); print('Rewrote', path)

if __name__ == '__main__': main()
