#!/usr/bin/env python3
"""Read-only OHLC replay of individual recorded V1.3.18 signal candidates.
Not a strategy/portfolio backtest. One independent fixed-capital hypothetical
trade per candidate. No actual L2, sub-minute sequence, funding, trailing or
ladder fills. Breakout waits for a touch during the next signal candle then
uses the following 1m open; Close uses the following 1m open after signal
confirmation. Ambiguous exit bars choose the stop. Missing data are excluded.
"""
import argparse, csv, json, math, sqlite3, sys
from pathlib import Path
from datetime import datetime
from collections import Counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
from paper import Paper, Settings
from contextlib import closing
MINUTE=60000

def replay(mode, event, candles, capital=1000., cost_pct=.01, hold=240):
    if event.get('entry_style')=='trend':return 'trend_replay_not_supported',None
    q=event.get('candidate')
    if not q or event.get('bar_ms') is None or 'settings' not in event:return 'missing_candidate',None
    e=Paper(mode,Settings(**event['settings']));e.experiment.update(event.get('experiment',{}))
    if e.ladder_profile:return 'ladder_not_supported',None
    start=int(event['bar_ms'])+e.timeframe*MINUTE
    side=q['side'];style=q['entry_style'];trigger=None
    if style=='close':
        if start not in candles:return 'missing_candle',None
        trigger=start;signal_price=q.get('close_price',event['close_price'])
    else:
        for k in range(e.timeframe):
            ts=start+k*MINUTE;bar=candles.get(ts)
            if bar is None:return 'missing_candle',None
            o,h,l,c=bar
            if (h>=q['level'] if side==1 else l<=q['level']):
                trigger=ts;signal_price=max(o,q['level']) if side==1 else min(o,q['level']);break
        if trigger is None:return 'no_breakout',None
    # Next minute after proxy trigger; no use of same minute future high/low to fill.
    en=trigger+MINUTE
    if en not in candles:return 'missing_candle',None
    slip=cost_pct/200+e.cfg.extra_slip_pct/100;fee=e.cfg.fee_pct/100
    fill=candles[en][0]*(1+side*slip)
    if e.tr_scalping and side*(fill-signal_price)>q.get('max_entry_adverse_price',q['stop_distance']):return 'entry_slippage_limit',None
    stop,target=e.levels(fill,q);risk=side*(fill-stop)
    if risk<=0 or stop<=0 or target<=0 or capital<=0:return 'invalid_stop',None
    qty=min(capital/(fill*(1+fee)),capital*e.cfg.risk_pct/100/risk)
    if qty<=0:return 'invalid_size',None
    for k in range(hold):
        ex=en+k*MINUTE;bar=candles.get(ex)
        if bar is None:return 'missing_candle',None
        o,h,l,c=bar
        stop_hit=(l<=stop if side==1 else h>=stop)
        tp_hit=(h>=target if side==1 else l<=target)
        if stop_hit:raw=min(o,stop) if side==1 else max(o,stop);reason='stop'
        elif tp_hit:raw=target;reason='target'
        elif k==hold-1:raw=c;reason='time_limit'
        else:continue
        price=raw*(1-side*slip);pnl=side*qty*(price-fill)-fee*qty*(price+fill)
        return 'completed',dict(mode=mode,signal_id=event.get('signal_id'),signal_reason=event.get('reason'),pattern=event['pattern'],regime=event.get('regime'),entry_style=style,side='long' if side==1 else 'short',entry_ms=en,exit_bar_ms=ex,entry=fill,exit=price,stop=stop,target=target,qty=qty,pnl=pnl,exit_reason=reason)
    return 'incomplete',None

def date_ms(s):
    d=datetime.fromisoformat(s)
    if d.tzinfo is None:raise ValueError('Specify an explicit UTC offset or Z in timestamps')
    return int(d.timestamp()*1000)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('database');p.add_argument('--mode',required=True);p.add_argument('--start',required=True);p.add_argument('--end',required=True)
    p.add_argument('--reason',default='all');p.add_argument('--capital',type=float,default=1000.);p.add_argument('--cost-pct',type=float,default=.01);p.add_argument('--hold-min',type=int,default=240);p.add_argument('--csv')
    a=p.parse_args();start,end=date_ms(a.start),date_ms(a.end)
    if not 0<end-start<=7*86400000 or not 1<=a.hold_min<=1440 or not math.isfinite(a.capital) or a.capital<=0 or not 0<=a.cost_pct<10:p.error('Max 7 days, hold 1–1440min, positive capital, cost 0–10%')
    uri=Path(a.database).resolve().as_uri()+'?mode=ro';counts=Counter();rows=[]
    with closing(sqlite3.connect(uri,uri=True)) as db:
        db.execute('PRAGMA query_only=ON')
        candles={t:(o,h,l,c) for t,o,h,l,c in db.execute('SELECT ts,o,h,l,c FROM candles WHERE ts>=? AND ts<?',(start-15*MINUTE,end+(a.hold_min+16)*MINUTE))}
        for payload, in db.execute("SELECT payload FROM execution_events WHERE mode=? AND ts>=? AND ts<? AND json_extract(payload,'$.event')='signal' ORDER BY id",(a.mode,start,end)):
            ev=json.loads(payload)
            if a.reason!='all' and a.reason!=ev.get('reason'):continue
            result,row=replay(a.mode,ev,candles,a.capital,a.cost_pct,a.hold_min);counts[result]+=1
            if row:rows.append(row)
    wins=sum(r['pnl']>0 for r in rows);gp=sum(max(0,r['pnl']) for r in rows);gl=sum(max(0,-r['pnl']) for r in rows)
    print(json.dumps(dict(mode=a.mode,counts=counts,completed=len(rows),win_rate=100*wins/len(rows) if rows else None,net_usdc=gp-gl,profit_factor=gp/gl if gl else None,model='Independent fixed-capital OHLC proxy; no shared equity, live depth, trailing, ladders, or 300ms execution'),indent=2))
    if a.csv and rows:
        with open(a.csv,'w',newline='',encoding='utf-8') as f:w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
if __name__=='__main__':main()
