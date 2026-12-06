"""LighterBot Pattern Breakout — frozen research baseline (2026-12-05).

Historical OHLC backtest only. Never submits real orders.
Dependencies: python -m pip install numpy numba
Run: python lighterbot_pattern_breakout.py BTCUSD_bitstamp_1min_2025.csv
Both trailing modes use identical entry, stop, sizing and market fill rules.
Costs are percentages of notional, not fractions, on the command line.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime
from pathlib import Path
import math
import numpy as np
from numba import njit

PATTERN_NAMES = {1: 'Hammer', -1: 'Shooting Star', 2: 'Bullish Engulfing',
                 -2: 'Bearish Engulfing', 3: 'Morning Star', -3: 'Evening Star'}

@njit
def pattern_at(b, i):
    """Return signed pattern length, low, high, using closed OHLC bars only.
    Longer patterns override shorter ones in the same direction.
    Conflicting directions are rejected. Historical warm-up: two bars.
    """
    if i < 2:
        return 0, 0., 0.
    o,h,l,c = b[i]
    body = abs(c-o); rng = h-l
    up = h-max(o,c); down = min(o,c)-l
    x,y = 0,0
    if rng > 0 and body >= .05*rng:
        if down >= 2*body and up <= .5*body: x=1
        if up >= 2*body and down <= .5*body: y=1
    ao,ah,al,ac = b[i-1]
    if ac<ao and c>o and o<=ac and c>=ao: x=2
    if ac>ao and c<o and o>=ac and c<=ao: y=2
    eo,eh,el,ec = b[i-2]
    sz = abs(ec-eo)
    if sz>0 and sz>=.5*(eh-el) and abs(ac-ao)<=.35*sz:
        if ec<eo and c>o and max(ao,ac)<=ec+.25*sz and c>=(eo+ec)/2: x=3
        if ec>eo and c<o and min(ao,ac)>=ec-.25*sz and c<=(eo+ec)/2: y=3
    if (x>0)==(y>0): return 0,0.,0.
    k=max(x,y)
    return (x if x else -y), np.min(b[i-k+1:i+1,2]), np.max(b[i-k+1:i+1,1])


TR_STOP_MULT = 0.20
TR_TARGET_FRACTION = 0.002

@njit
def true_range(high, low, previous_close):
    return max(high-low, abs(high-previous_close), abs(low-previous_close))

@njit
def tr_levels(entry, side, distance):
    return entry-side*distance, entry*(1+side*TR_TARGET_FRACTION)

@njit
def tr_stop_distance(high, low, previous_close):
    return TR_STOP_MULT*true_range(high,low,previous_close)

@njit
def atr5_at(b, i):
    """Five closed true ranges; each needs its preceding close."""
    if i < 5: return 0.
    total=0.
    for j in range(i-4,i+1):
        total+=true_range(b[j,1],b[j,2],b[j-1,3])
    return total/5.

@njit
def tr_entry_allowed(fill, side, signal_price, max_distance):
    # One-sided limit in price units; favorable moves are not rejected.
    return side*(fill-signal_price) <= max_distance + 1e-9

@njit
def patterns(b):
    n=len(b); sig=np.zeros(n,np.int8); lo=np.zeros(n); hi=np.zeros(n)
    for i in range(2,n):
        code,lo[i],hi[i]=pattern_at(b,i)
        sig[i]=1 if code>0 else -1 if code<0 else 0
    return sig,lo,hi

@njit
def backtest(a,b,sig,lo,hi,tf,trail_mode,entry_slip,exit_slip,fee,
             capital,risk,buffer,rr,trail_n,delay_entry,legacy_fills):
    """All fractions (0.00005 = 0.005%). All orders modeled as market.
    trail_mode: 0 disabled, 1 profit only, 2 always.
    delay_entry: next-minute open stress test, not the baseline strategy.
    legacy_fills: TP at target rather than price-improved opening gap.
    OHLC cannot identify intrabar price sequence or actual execution.
    Same-bar ambiguity: stop first; pre-entry open not used for gap exit.
    """
    eq=capital; peak=eq; dd=0.; side=0; q=0.; entry=0.; stop=0.; tp=0.; entbar=-1
    watch=0; level=0.; sigstop=0.; pending=0; pstop=0.
    n=0; wins=0; gp=0.; gl=0.; orders=0; entj=0; duration=0; entryfee=0.
    for j in range(len(a)):
        o,h,l,c=a[j]; i=j//tf; k=i-1; new=False
        s=0; raw=0.; st=0.
        if j%tf==0:
            if side!=0 and trail_mode>0 and i>entbar and k>=trail_n-1:
                if trail_mode==2 or side*(b[k,3]-entry)>=0:
                    if side==1: stop=max(stop,np.min(b[k-trail_n+1:k+1,2]))
                    else: stop=min(stop,np.max(b[k-trail_n+1:k+1,1]))
            watch=0
            if side==0 and pending==0 and k>=2 and sig[k]!=0:
                watch=sig[k]; level=hi[k] if watch==1 else lo[k]
                sigstop=lo[k]*(1-buffer) if watch==1 else hi[k]*(1+buffer)
        if side==0 and pending!=0:
            s=pending; raw=o*(1+s*entry_slip); st=pstop; pending=0
        if side==0 and s==0 and watch!=0:
            if (watch==1 and h>=level) or (watch==-1 and l<=level):
                orders+=1; w=watch; watch=0
                if delay_entry:
                    pending=w; pstop=sigstop
                else:
                    s=w; base=max(o,level) if w==1 else min(o,level)
                    raw=base*(1+s*entry_slip); st=sigstop
        if s!=0:
            r=s*(raw-st)
            if r>0 and eq>0:
                side=s; entry=raw; stop=st; tp=entry+side*rr*r
                q=min(eq/entry,eq*risk/r)
                entryfee=q*entry*fee; eq-=entryfee
                new=True; entbar=i; entj=j
            watch=0
        if side!=0:
            x=0.
            if side==1:
                if not new and o<=stop: x=o
                elif not new and o>=tp and not legacy_fills: x=o
                elif l<=stop: x=stop
                elif h>=tp: x=tp
            else:
                if not new and o>=stop: x=o
                elif not new and o<=tp and not legacy_fills: x=o
                elif h>=stop: x=stop
                elif l<=tp: x=tp
            if j==len(a)-1 and x==0: x=c
            if x>0:
                fill=x*(1-side*exit_slip); exitfee=q*fill*fee
                pnl=side*q*(fill-entry)-exitfee-entryfee
                eq+=pnl+entryfee; n+=1; duration+=j-entj+1
                if pnl>0: wins+=1; gp+=pnl
                else: gl-=pnl
                side=0
        mark=eq if side==0 else eq+side*q*(c*(1-side*exit_slip)-entry)-q*c*fee
        peak=max(peak,mark); dd=max(dd,1-mark/peak)
        if eq<=0: break
    return eq,100*(eq/capital-1),100*dd,n,100*wins/max(n,1),gp/gl if gl>0 else math.inf,duration/max(n,1),orders



@njit
def backtest_tr(a,b,sig,lo,hi,tf,entry_slip,exit_slip,fee,capital,risk,delayed=True,entry_filter=True,hybrid=False):
    """TR Scalping, Profit Only. With delayed=True, triggers fill next minute open
    on BOTH sides. This is a coarse stress test, not a 300 ms/1 s fill model.
    With delayed=False, OHLC touch proxy (stop first on ambiguous candles).
    """
    eq=capital; peak=eq; dd=0.; side=0; qty=0.; entry=0.; stop=0.; tp=0.
    watch=0; level=0.; distance=0.; pending=0; p_dist=0.; p_signal=0.; p_limit=0.; entry_limit=0.; exit_pending=False
    n=0; wins=0; gp=0.; gl=0.; orders=0; entj=0; duration=0.; entryfee=0.
    for j in range(len(a)):
        o,h,l,c=a[j]; k=j//tf-1; new=False
        if j%tf==0:
            if side!=0 and not exit_pending and k>=0 and side*(b[k,3]-entry)>=0:
                stop=max(stop,b[k,2]) if side==1 else min(stop,b[k,1])
            watch=0
            if side==0 and pending==0 and k>=(5 if hybrid else 2) and sig[k]!=0:
                entry_limit=tr_stop_distance(b[k,1],b[k,2],b[k-1,3])
                distance=max(entry_limit,TR_STOP_MULT*atr5_at(b,k)) if hybrid else entry_limit
                if distance>0:
                    watch=sig[k]; level=hi[k] if watch==1 else lo[k]
        # An exit triggered on a previous minute executes before this minute's prices.
        if side!=0 and exit_pending:
            fill=o*(1-side*exit_slip); exitfee=qty*fill*fee
            pnl=side*qty*(fill-entry)-exitfee-entryfee
            eq+=pnl+entryfee; n+=1; duration+=j-entj+1
            if pnl>0: wins+=1; gp+=pnl
            else: gl-=pnl
            side=0; exit_pending=False
        s=0; raw=0.; dist=0.; signal_price=0.; limit=0.
        if side==0 and pending!=0:
            s=pending; raw=o*(1+s*entry_slip); dist=p_dist; signal_price=p_signal; limit=p_limit; pending=0
        if side==0 and s==0 and watch!=0:
            if (watch==1 and h>=level) or (watch==-1 and l<=level):
                orders+=1; w=watch; watch=0
                signal_price=max(o,level) if w==1 else min(o,level)
                if delayed:
                    if j+1<len(a): pending=w; p_dist=distance; p_signal=signal_price; p_limit=entry_limit
                else:
                    s=w; raw=signal_price*(1+s*entry_slip); dist=distance; limit=entry_limit
        if s!=0:
            if eq>0 and dist>0 and raw>0 and (not entry_filter or tr_entry_allowed(raw,s,signal_price,limit)):
                side=s; entry=raw; stop,tp=tr_levels(entry,side,dist)
                if stop>0 and tp>0:
                    qty=min(eq/(entry*(1+fee)),eq*risk/dist)
                    entryfee=qty*entry*fee; eq-=entryfee; entj=j; new=True
                else: side=0
            watch=0
        if side!=0:
            x=0.
            if side==1:
                if (not new or delayed) and o<=stop: x=o
                elif (not new or delayed) and o>=tp: x=o
                elif l<=stop: x=stop
                elif h>=tp: x=tp
            else:
                if (not new or delayed) and o>=stop: x=o
                elif (not new or delayed) and o<=tp: x=o
                elif h>=stop: x=stop
                elif l<=tp: x=tp
            if j==len(a)-1: x=c if delayed or x==0 else x
            elif delayed and x>0: exit_pending=True; x=0.
            if x>0:
                fill=x*(1-side*exit_slip); exitfee=qty*fill*fee
                pnl=side*qty*(fill-entry)-exitfee-entryfee
                eq+=pnl+entryfee; n+=1; duration+=j-entj+1
                if pnl>0: wins+=1; gp+=pnl
                else: gl-=pnl
                side=0; exit_pending=False
        mark=eq if side==0 else eq+side*qty*(c*(1-side*exit_slip)-entry)-qty*c*fee
        peak=max(peak,mark); dd=max(dd,1-mark/peak)
        if eq<=0: break
    return eq,100*(eq/capital-1),100*dd,n,100*wins/max(n,1),gp/gl if gl>0 else math.inf,duration/max(n,1),orders


def load_csv(path):
    rows=[]; previous=None
    with open(path, newline='', encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            t=datetime.fromisoformat(row['datetime_utc'].replace('Z','+00:00'))
            if t.tzinfo is None: raise ValueError('UTC timestamp needs timezone')
            if previous is not None and (t-previous).total_seconds()!=60:
                raise ValueError(f'Non-contiguous minute data at {t}')
            if not rows: first=t
            previous=t
            o,h,l,c=(float(row[k]) for k in ('open','high','low','close'))
            if not all(math.isfinite(x) and x>0 for x in (o,h,l,c)) or h<max(o,c) or l>min(o,c) or l>h:
                raise ValueError(f'Invalid OHLC at {t}')
            rows.append((o,h,l,c))
    if not rows: raise ValueError('Empty CSV')
    return np.array(rows,dtype=np.float64),first,previous


def aggregate(a,tf):
    z=a[:len(a)//tf*tf].reshape(-1,tf,4)
    return np.column_stack((z[:,0,0],z[:,:,1].max(1),z[:,:,2].min(1),z[:,-1,3]))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('csv',type=Path)
    p.add_argument('--timeframes',nargs='+',type=int,default=[1])
    p.add_argument('--costs',nargs='+',type=float,default=[.005,.01,.015,.02,.03],help='Round-trip spread + slippage in percent')
    p.add_argument('--mode',choices=['both','profit','always','off'],default='both')
    p.add_argument('--capital',type=float,default=1000)
    p.add_argument('--risk',type=float,default=2,help='Percent of equity at initial stop before execution costs')
    p.add_argument('--buffer',type=float,default=.1,help='Initial stop buffer in percent')
    p.add_argument('--rr',type=float,default=7)
    p.add_argument('--trail-candles',type=int,default=1)
    p.add_argument('--fee',type=float,default=0,help='Exchange fee per side in percent')
    p.add_argument('--delay-entry',action='store_true')
    p.add_argument('--legacy-fills',action='store_true',help='Use fixed TP fills as in earlier audit')
    args=p.parse_args()
    if not (args.capital>0 and 0<args.risk<=100 and 0<=args.buffer<100 and args.rr>0 and args.trail_candles>=1 and 0<=args.fee<100 and all(0<=c<100 for c in args.costs) and all(t>=1 for t in args.timeframes)):
        p.error('Invalid parameter range')
    a,first,last=load_csv(args.csv)
    print(f'Data: {len(a):,} bars | {first} to {last}')
    print('OHLC research only; funding and exchange liquidation not modeled.')
    print('TF,mode,cost_pct,end_equity,return_pct,DD_pct,trades,win_pct,PF,avg_hold_min,signals')
    modes={'profit':1,'always':2,'off':0}
    for tf in args.timeframes:
        if len(a)<tf*3 or first.minute%tf!=0 or 60%tf!=0:
            p.error('Timeframes must divide 60 and start on a matching minute boundary')
        aa=a[:len(a)//tf*tf]; b=aggregate(aa,tf); sig,lo,hi=patterns(b)
        for name in (['profit','always'] if args.mode=='both' else [args.mode]):
            for cost in args.costs:
                r=backtest(aa,b,sig,lo,hi,tf,modes[name],cost/200,cost/200,args.fee/100,args.capital,args.risk/100,args.buffer/100,args.rr,args.trail_candles,args.delay_entry,args.legacy_fills)
                print(f'{tf},{name},{cost:g},'+','.join(f'{v:.6f}' if isinstance(v,float) else str(v) for v in r))

if __name__=='__main__':
    main()
