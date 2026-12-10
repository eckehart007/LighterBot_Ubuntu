"""Read-only dashboard reporting. No changes to trading state or database schema."""
import math
import sqlite3
import time
from contextlib import closing

WINDOWS = {'1h': 3600000, '6h': 21600000, '12h': 43200000, '24h': 86400000, '7d': 604800000, 'all': None}

def number(v):
    return isinstance(v, (int, float)) and math.isfinite(v)

def report(path, runs, now, period):
    window = WINDOWS[period]
    starts = {m: max(t, now-window) if window else t for m,t in runs.items() if isinstance(t,int) and 0<t<=now}
    rows = {m: dict(run_started_ms=runs[m], from_ms=t, pnl=0., trades=0, wins=0, gp=0., gl=0., entry_sum=0., entry_n=0, exit_sum=0., exit_n=0, ret_n=0,ret_mean=0.,ret_m2=0.,hold_n=0,hold_sum=0.) for m,t in starts.items()}
    if not starts: return {'period':period,'asof_ms':now,'rows':rows}
    # Query-only connection; cancel a long report rather than burden the bot.
    deadline=time.monotonic()+5
    with closing(sqlite3.connect(path,timeout=1)) as db:
        db.execute('PRAGMA query_only=ON')
        db.set_progress_handler(lambda: int(time.monotonic()>deadline), 1000)
        db.execute('BEGIN')
        import json
        earliest=min(starts.values())
        for m,payload in db.execute("SELECT mode,payload FROM trades WHERE CAST(json_extract(payload,'$.exit_ms') AS INTEGER) BETWEEN ? AND ?",(earliest,now)):
            if m not in rows: continue
            p=json.loads(payload); r=rows[m]; t=p.get('exit_ms'); v=p.get('pnl')
            if p.get('run_started_ms')!=runs[m] or not number(t) or t<starts[m] or not number(v):continue
            r['pnl']+=v; r['trades']+=1; r['wins']+=v>0; r['gp']+=max(0,v);r['gl']+=max(0,-v)
            qty=p.get('initial_qty') or p.get('qty');price=p.get('entry')
            if number(qty) and number(price) and qty*price>0:
                x=100*v/(qty*price);r['ret_n']+=1;delta=x-r['ret_mean'];r['ret_mean']+=delta/r['ret_n'];r['ret_m2']+=delta*(x-r['ret_mean'])
            if number(p.get('entry_ms')) and t>=p['entry_ms']:
                r['hold_n']+=1;r['hold_sum']+=(t-p['entry_ms'])/60000
        for m,t,payload in db.execute('SELECT mode,ts,payload FROM execution_events WHERE ts BETWEEN ? AND ?',(earliest,now)):
            if m not in rows or t<starts[m]:continue
            p=json.loads(payload); event=p.get('event'); v=p.get('slippage_pct')
            if not number(v):continue
            if event=='entry': k='entry'
            elif event in ('exit','partial_exit','ladder_exit'): k='exit'
            else: continue
            rows[m][k+'_sum']+=v;rows[m][k+'_n']+=1
        db.rollback()
    for r in rows.values():
        r['trade_volatility_pct']=math.sqrt(max(0.,r.pop('ret_m2')/r['ret_n'])) if r['ret_n']>=2 else None
        r['avg_hold_min']=r.pop('hold_sum')/r['hold_n'] if r['hold_n'] else None
        for k in ('entry','exit'):
            r[k+'_slippage_pct']=r.pop(k+'_sum')/r[k+'_n'] if r[k+'_n'] else None
    return {'period':period,'asof_ms':now,'rows':rows}
