#!/usr/bin/env python3
"""Offline quote-sample replay of the actual V1.3.19 engines.
Observed completed minute OHLC and sampled bid/ask only. Midquote substitutes for
trade ticks; historical book sizes unavailable (unlimited top-of-book proxy).
No backfilled candles, no synthetic gap candles, no lookahead, no live orders.
"""
import argparse, csv, copy, math, os, sqlite3, sys, statistics, multiprocessing as mp
from collections import deque
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
os.environ.setdefault('NUMBA_DISABLE_JIT','1')
from paper import Settings, TrendPaper
from depth import DepthPaper
from research import CandleFrame,TIMEFRAMES
from analytics import multi_regime
from v319 import NEW_MODES,MIXED,MixedPaper,make_new,label
MIN=60000
DATA=None

def prepare(db):
    with sqlite3.connect(Path(db).resolve().as_uri()+'?mode=ro',uri=True) as c:
        candles={r[0]//MIN:r for r in c.execute('SELECT ts,o,h,l,c FROM candles ORDER BY ts')}
        quotes=list(c.execute('SELECT ts,bid,ask FROM quotes WHERE bid>0 AND ask>=bid ORDER BY ts'))
    if not quotes:raise ValueError('No quotes')
    history={tf:deque(maxlen=260) for tf in TIMEFRAMES};partial={tf:[] for tf in TIMEFRAMES}
    events=[];i=0;gap_since_quote=False
    for minute in range(quotes[0][0]//MIN,quotes[-1][0]//MIN+1):
        previous=candles.get(minute-1);gapped=previous is None;gap_since_quote|=gapped;frames={};reg={}
        for tf in TIMEFRAMES:
            h=history[tf];p=partial[tf];closed=None
            if previous is None:h.clear();p.clear()
            else:
                if previous[0]//MIN%tf==0:p.clear()
                if p and previous[0]!=p[-1][0]+MIN:p.clear();h.clear()
                p.append(previous)
                if minute%tf==0:
                    if len(p)==tf and p[0][0]==(minute-tf)*MIN:
                        b=[p[0][1],max(x[2] for x in p),min(x[3] for x in p),p[-1][4]];h.append(b);closed=((minute-tf)*MIN,*b)
                    else:h.clear()
                    p.clear()
            f=CandleFrame(tf);f.bars=list(h);f.closed=closed;f.bucket=minute//tf;f.last_minute=minute;f.gapped=gapped;frames[tf]=f
            reg[f'{tf}m_ma']=multi_regime([b[3] for b in h],(.030,.020,.010),.10,minute*MIN,None)
        j=i
        while j<len(quotes) and quotes[j][0]//MIN==minute:j+=1
        if j>i:
            intra={tf:copy.copy(f) for tf,f in frames.items()}
            for f in intra.values():f.closed=None
            events.append((i,j,frames,intra,reg,gap_since_quote));gap_since_quote=False
        i=j
    return quotes,events,len(candles)

def run(task):
    mode,policy=task;quotes,events,_=DATA;cfg=Settings();e=MixedPaper(mode,cfg,preempt=policy!='wait') if mode in MIXED else make_new(mode,cfg) if mode in NEW_MODES else TrendPaper(mode,cfg) if mode.startswith('trend_') else DepthPaper(mode,cfg)
    e.start();pnl=[];returns=[];holds=[];short_n=0;priority_exits=0;size=1e6
    def active():return bool(e.position or e.pending or e.watch or isinstance(e,MixedPaper) and (e.wait_short or any(x.watch for x in e.legs)))
    for i,j,frames,intra,reg,gapped in events:
        if e.risk_halt and not e.position and not e.pending:break
        if gapped:e.gap()
        if isinstance(e,MixedPaper):e.set_regimes(reg)
        e.current_regime=reg[e.regime_key if isinstance(e,TrendPaper) else '1m_ma']['regime']
        for k in range(i,j):
            if k!=i and not active():break
            t,b,a=quotes[k];f=frames if k==i else intra;price=(b+a)/2
            if isinstance(e,MixedPaper):e.tick_all(t,price,t,f)
            else:e.tick(t,price,t,f[e.timeframe])
            q=e.pending
            if q and q['kind']=='entry' and t>q['due']+e.cfg.max_quote_age_ms:e.pending=None;e.rejected+=1
            if isinstance(e,DepthPaper) and (not isinstance(e,MixedPaper) or e.depth_execution()):
                if isinstance(e,MixedPaper):e.mark(b,a,t)
                event=e.quote_depth(t,[(b,size)],[(a,size)],t,k)
            else:event=e.quote(t,b,a,size,size,t)
            if event and event.get('trade'):
                tr=event['trade'];v=tr['pnl'];pnl.append(v);notional=tr['entry']*(tr.get('initial_qty') or tr['qty']);returns.append(100*v/notional if notional else 0);holds.append((tr['exit_ms']-tr['entry_ms'])/MIN)
                short_n+=tr.get('leg')=='short';priority_exits+=tr['reason']=='extended_short_priority'
    _,b,a=quotes[-1];eq=e.equity(b,a);n=len(pnl)
    return dict(mode=mode,name=label(mode),priority_policy=policy,return_pct=100*(eq/1000-1),realized_pct=100*(e.balance/1000-1),trades=n,win_rate_pct=100*sum(x>0 for x in pnl)/n if n else '',profit_factor=e.gp/e.gl if e.gl else 'inf' if e.gp else '',max_drawdown_pct=e.dd*100,trade_volatility_pct=statistics.pstdev(returns) if n>=2 else '',avg_hold_min=statistics.mean(holds) if holds else '',peak_pct=100*(e.peak/1000-1),risk_halt=e.risk_halt['reason'] if e.risk_halt else '',open_position=bool(e.position),rejected=e.rejected,short_leg_trades=short_n,priority_exits=priority_exits)

def main():
    global DATA
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('db');p.add_argument('output');p.add_argument('--workers',type=int,default=2);p.add_argument('--wait-policy',action='store_true');p.add_argument('--filter',default='');a=p.parse_args()
    DATA=prepare(a.db);print(f'Loaded {DATA[2]} candles, {len(DATA[0])} quotes, {len(DATA[1])} minutes with quotes',flush=True)
    tasks=[(m,'preempt' if m in MIXED else '') for m in (*NEW_MODES,'trend_extended_short_only','profit_depth_3m','profit_depth_15m') if a.filter in m]
    if a.wait_policy:tasks.extend((m,'wait') for m in MIXED if a.filter in m)
    pool=mp.get_context('fork').Pool(max(1,a.workers)) if a.workers>1 and 'fork' in mp.get_all_start_methods() else None
    try:
        result=pool.imap_unordered(run,tasks,chunksize=1) if pool else map(run,tasks)
        with open(a.output,'w',newline='',encoding='utf-8-sig') as file:
            writer=None
            for i,r in enumerate(result,1):
                if writer is None:writer=csv.DictWriter(file,fieldnames=r.keys());writer.writeheader()
                writer.writerow(r);file.flush()
                if i%20==0 or i==len(tasks):print(f'{i}/{len(tasks)} replayed',flush=True)
    finally:
        if pool:pool.close();pool.join()
if __name__=='__main__':main()
