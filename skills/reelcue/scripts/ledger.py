"""Store only hashes. Keep detailed manifests in individual project folders."""
import argparse,sqlite3,json,hashlib
from pathlib import Path
def check(path,manifest,commit=False):
    items=set()
    for role in ('foreground_sha256','motifs'):
        for v in manifest[role]:
            text=json.dumps(v,separators=(',',':'),sort_keys=True)
            items.add((role,hashlib.sha256(text.encode()).hexdigest()))
    if not items:raise ValueError('Record a principal rhythm or motif')
    with sqlite3.connect(path) as c:
        c.execute('CREATE TABLE IF NOT EXISTS used(role TEXT,hash TEXT,PRIMARY KEY(role,hash))')
        hits=[i for i in sorted(items) if c.execute('SELECT 1 FROM used WHERE role=? AND hash=?',i).fetchone()]
        if commit and not hits:c.executemany('INSERT INTO used VALUES(?,?)',sorted(items))
    return hits
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('ledger',type=Path)
    p.add_argument('manifest',type=Path)
    p.add_argument('--commit',action='store_true')
    a=p.parse_args()
    hits=check(a.ledger,json.loads(a.manifest.read_text('utf-8-sig')),a.commit)
    print(json.dumps(dict(exact_matches=hits)))
    raise SystemExit(bool(hits))
