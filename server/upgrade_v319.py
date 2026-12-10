"""Run while old service is STOPPED and every legacy paper position is closed.
Writes only a frozen mode allowlist, never changes SQLite history or state.
"""
import argparse,json,math,sqlite3,os
from pathlib import Path
from datetime import datetime,timezone
registry=json.loads(Path(__file__).with_name("registry_v319.json").read_text(encoding="utf-8"))
MODES=tuple(registry["legacy_modes"]);NEW_MODES=tuple(registry["new_modes"])

def select(db,apply=False):
    row=db.execute('SELECT payload FROM config WHERE id=1').fetchone(); capital=json.loads(row[0]).get('capital',1000) if row else 1000
    states={m:json.loads(p) for m,p in db.execute('SELECT mode,payload FROM state')}
    missing=set(MODES)-states.keys()
    if missing:raise ValueError(f'{len(missing)} legacy modes missing from state; refuse pruning')
    blocked=[m for m,x in states.items() if x.get('position') or x.get('pending') or (m in MODES and x.get('enabled'))]
    if apply and blocked:raise ValueError(f'{len(blocked)} open/pending/enabled modes: '+', '.join(blocked))
    # Flat balances are exact final realized equity. Preview with open accounts uses saved equity.
    values={m:float(states[m]['equity'] if states[m].get('position') else states[m]['balance']) for m in MODES}
    if not all(map(math.isfinite,values.values())):raise ValueError('Nonfinite equity')
    keep=[m for m in MODES if values[m]>capital];zero=[m for m in MODES if values[m]==capital];negative=[m for m in MODES if values[m]<capital]
    return dict(version='1.3.19',created_utc=datetime.now(timezone.utc).isoformat(),capital=capital,keep=keep,zero=zero,negative=negative,blocked=blocked,new_count=len(NEW_MODES),total=len(keep)+len(NEW_MODES),equities=values)

def main():
    p=argparse.ArgumentParser();p.add_argument('db',type=Path);p.add_argument('--apply',action='store_true');a=p.parse_args()
    path=a.db.resolve();target=path.with_name('active_v319.json')
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:d=select(db,a.apply)
    print(f"Keep {len(d['keep'])}; negative {len(d['negative'])}; zero {len(d['zero'])}; new {d['new_count']}; total {d['total']}; blocked {len(d['blocked'])}")
    for m in d['blocked']:print('BLOCKED:',m)
    if a.apply:
        if target.exists():raise SystemExit('Manifest already exists; preserve the original selection, do not re-prune every restart.')
        temp=target.with_suffix('.tmp');temp.write_text(json.dumps(d,indent=2));os.replace(temp,target);print('Wrote',target)
if __name__=='__main__':main()
