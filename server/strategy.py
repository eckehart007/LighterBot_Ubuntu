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



# Extended Groww pattern set; kept separate from frozen six-pattern baseline.
EXTENDED_NAMES = {1: 'Hammer', 2: 'Bullish Engulfing', 3: 'Morning Star', 4: 'Piercing Line', 5: 'Bullish Harami', 6: 'Three White Soldiers', 7: 'Inverted Hammer', 8: 'Dragonfly Doji Bullish', 9: 'Bullish Abandoned Baby', 10: 'Three Inside Up', 11: 'Three Outside Up', 12: 'Bullish Kicker', 13: 'Tweezer Bottom', 14: 'Rising Three Methods', 15: 'Concealing Baby Swallow', 16: 'Mat Hold', 17: 'Bullish Separating Lines', 18: 'Bullish Belt Hold', 19: 'Three-Line Strike', 20: 'Ladder Bottom', 21: 'Meeting Lines', -1: 'Shooting Star', -2: 'Bearish Engulfing', -3: 'Evening Star', -4: 'Bearish Belt Hold', -5: 'Three Black Crows', -6: 'Bearish Three-Line Strike', -7: 'Bearish Hanging Man', -8: 'Upside Gap Two Crows', -9: 'Bearish Harami', -10: 'Bearish Doji Star', -11: 'Bearish Abandoned Baby', -12: 'Bearish Tweezer Top', -13: 'Bearish Kicker', -14: 'Bearish Three Inside Down', -15: 'Bearish Three Outside Down', -16: 'Bearish Mat Hold', -17: 'Dark Cloud Cover'}
# Candle counts, indexed by absolute pattern code (zero unused).
_EXT_LONG = np.array([0,1,2,3,2,2,3,1,1,3,3,3,2,2,5,4,5,2,1,4,5,2],dtype=np.int64)
_EXT_SHORT = np.array([0,1,2,3,1,3,4,1,3,2,3,3,2,2,3,3,5,2],dtype=np.int64)

@njit
def extended_matches(b, i):
    """Boolean masks for all 38 definitions. Only closed data <= i.
    Context: 3 preceding closes for ambiguous single-candle reversals.
    Near equal prices: 5% of the larger candle range; strict gaps remain strict.
    """
    bull=np.zeros(22,np.bool_); bear=np.zeros(18,np.bool_)
    if i<5: return bull,bear
    o=b[i-4:i+1,0][::-1]; h=b[i-4:i+1,1][::-1]; l=b[i-4:i+1,2][::-1]; c=b[i-4:i+1,3][::-1]
    r=h-l; body=np.abs(c-o); top=np.maximum(c,o); bot=np.minimum(c,o)
    up=h-top; dn=bot-l
    green=c>o; red=c<o
    large=(r>0)&(body>=.6*r)
    doji=(r>0)&(body<=.05*r)
    lower=(r[0]>0 and body[0]>.05*r[0] and dn[0]>=2*body[0] and up[0]<=.5*body[0])
    upper=(r[0]>0 and body[0]>.05*r[0] and up[0]>=2*body[0] and dn[0]<=.5*body[0])
    downtrend=c[1]<c[2] and c[2]<c[3]
    uptrend=c[1]>c[2] and c[2]>c[3]
    tol=.05*max(r[0],r[1])
    mid=(o[1]+c[1])/2
    eng_up=red[1] and green[0] and o[0]<=c[1] and c[0]>=o[1]
    eng_dn=green[1] and red[0] and o[0]>=c[1] and c[0]<=o[1]
    har_up=red[1] and large[1] and green[0] and body[0]<=.6*body[1] and bot[0]>=bot[1] and top[0]<=top[1]
    har_dn=green[1] and large[1] and red[0] and body[0]<=.6*body[1] and bot[0]>=bot[1] and top[0]<=top[1]
    bull[1]=lower and downtrend
    bear[1]=upper and uptrend
    bull[2]=eng_up; bear[2]=eng_dn
    bull[3]=red[2] and large[2] and body[1]<=.35*body[2] and top[1]<=c[2]+.25*body[2] and green[0] and c[0]>=(o[2]+c[2])/2
    bear[3]=green[2] and large[2] and body[1]<=.35*body[2] and bot[1]>=c[2]-.25*body[2] and red[0] and c[0]<=(o[2]+c[2])/2
    bull[4]=red[1] and large[1] and green[0] and o[0]<=c[1] and mid<c[0]<o[1]
    bull[5]=har_up; bear[9]=har_dn
    bull[6]=green[0] and green[1] and green[2] and large[0] and large[1] and large[2] and c[0]>c[1]>c[2] and bot[1]<=o[0]<=top[1] and bot[2]<=o[1]<=top[2]
    bear[5]=red[0] and red[1] and red[2] and large[0] and large[1] and large[2] and c[0]<c[1]<c[2]
    bull[7]=upper and downtrend
    bear[7]=lower and uptrend
    bull[8]=doji[0] and downtrend and dn[0]>=.75*r[0] and up[0]<=.1*r[0]
    bull[9]=red[2] and large[2] and doji[1] and h[1]<l[2] and green[0] and large[0] and l[0]>h[1]
    bear[11]=green[2] and large[2] and doji[1] and l[1]>h[2] and red[0] and large[0] and h[0]<l[1]
    bull[10]=red[2] and large[2] and green[1] and body[1]<=.6*body[2] and bot[1]>=bot[2] and top[1]<=top[2] and c[1]>(o[2]+c[2])/2 and green[0] and c[0]>o[2]
    bear[14]=green[2] and large[2] and red[1] and body[1]<=.6*body[2] and bot[1]>=bot[2] and top[1]<=top[2] and red[0] and c[0]<c[1]
    bull[11]=red[2] and green[1] and o[1]<=c[2] and c[1]>=o[2] and green[0] and c[0]>c[1]
    bear[15]=green[2] and red[1] and o[1]>=c[2] and c[1]<=o[2] and red[0] and c[0]<c[1]
    bull[12]=red[1] and large[1] and green[0] and large[0] and body[0]>body[1] and o[0]>c[1]
    bear[13]=green[1] and large[1] and red[0] and large[0] and o[0]<o[1] and c[0]<c[1]
    bull[13]=red[1] and green[0] and abs(l[0]-l[1])<=tol and abs(body[0]-body[1])<=.25*max(body[0],body[1])
    bear[12]=green[1] and red[0] and abs(h[0]-h[1])<=tol
    inner_down=True; inner_up=True
    for j in range(1,4):
        inner_down=inner_down and red[j] and body[j]<=.5*body[4] and l[j]>=l[4] and h[j]<=h[4]
        inner_up=inner_up and green[j] and body[j]<=.5*body[4] and l[j]>=l[4] and h[j]<=h[4]
    bull[14]=green[4] and large[4] and inner_down and green[0] and large[0] and c[0]>h[4]
    bull[16]=bull[14] and c[1]<c[2]<c[3]
    bear[16]=red[4] and large[4] and inner_up and red[0] and large[0] and c[0]<c[4]
    bull[15]=red[3] and large[3] and red[2] and large[2] and body[1]<=.5*body[2] and h[1]<l[2] and red[0] and large[0] and h[0]>=h[1] and l[0]<=l[1]
    bull[17]=red[1] and green[0] and abs(o[0]-o[1])<=tol and c[2]>c[3]>c[4]
    bull[18]=green[0] and large[0] and dn[0]<=.05*r[0] and up[0]<=.15*r[0] and downtrend
    bear[4]=red[0] and large[0] and up[0]<=.05*r[0] and dn[0]<=.15*r[0] and uptrend
    bull[19]=green[3] and green[2] and green[1] and red[0] and large[0] and o[0]>c[1] and c[0]<o[3]
    bear[6]=red[3] and red[2] and red[1] and green[0] and large[0] and o[0]<c[1] and c[0]>o[3]
    bull[20]=red[4] and red[3] and red[2] and large[4] and large[3] and large[2] and body[1]<=.5*body[2] and green[0] and large[0]
    bull[21]=red[1] and large[1] and green[0] and large[0] and o[0]<c[1] and abs(c[0]-c[1])<=tol
    bear[8]=green[2] and large[2] and red[1] and red[0] and bot[1]>top[2] and bot[0]>top[2] and c[0]<c[1]
    # Doji Star needs the third bearish confirmation described in the article.
    bear[10]=green[2] and large[2] and doji[1] and red[0] and c[0]<bot[1]
    bear[17]=green[1] and large[1] and red[0] and o[0]>h[1] and c[0]<mid and c[0]>o[1]
    return bull,bear

@njit
def extended_pattern_at(b,i):
    bull,bear=extended_matches(b,i)
    x=0; y=0; nx=0; ny=0
    for j in range(1,len(bull)):
        if bull[j] and _EXT_LONG[j]>=nx:
            x=j; nx=_EXT_LONG[j]
    for j in range(1,len(bear)):
        if bear[j] and _EXT_SHORT[j]>=ny:
            y=j; ny=_EXT_SHORT[j]
    # As in baseline, any opposite-direction conflict skips the signal.
    if (x==0)==(y==0): return 0,0.,0.
    k=max(nx,ny)
    return (x if x else -y),np.min(b[i-k+1:i+1,2]),np.max(b[i-k+1:i+1,1])

@njit
def extended_patterns(b):
    n=len(b); sig=np.zeros(n,np.int8); lo=np.zeros(n); hi=np.zeros(n)
    for i in range(5,n):
        code,lo[i],hi[i]=extended_pattern_at(b,i)
        sig[i]=1 if code>0 else -1 if code<0 else 0
    return sig,lo,hi


# Fixed research whitelist: positive realized P&L in both original Breakout and Close,
# 2026-12-07/08 paper session. Do not select alternate overlapping patterns.
PROFITABLE_PATTERN_CODES = np.array([-12, -9, -4, -3, 1, 18], dtype=np.int64)

@njit
def profitable_pattern_allowed(code):
    for allowed in PROFITABLE_PATTERN_CODES:
        if code == allowed:
            return True
    return False

@njit
def profitable_patterns(b):
    n=len(b); sig=np.zeros(n,np.int8); lo=np.zeros(n); hi=np.zeros(n)
    for i in range(5,n):
        code,low,high=extended_pattern_at(b,i)
        if profitable_pattern_allowed(code):
            sig[i]=1 if code>0 else -1
            lo[i]=low; hi[i]=high
    return sig,lo,hi


TR_STOP_MULT = 0.20
TR_TARGET_FRACTION = 0.002
MICRO_TARGET_FRACTION = 0.0005
MICRO_WARMUP_MULT = 0.075
MICRO_COST_WINDOW = 30
LADDER_TARGETS = np.array([.0002,.0005,.00075,.0015,.002])
LADDER_STOPS = np.array([0.,.0002,.0005,.001,.0015])
LADDER_WEIGHTS = np.array([[.30,.20,.15,.15,.10],[.10,.10,.15,.15,.20],[0.,.05,.05,.10,.20]])
AGGRESSIVE_STOPS = np.array([0.,0.,0.,.001,.0015])
AGGRESSIVE_LOCK_TRIGGER = .001
AGGRESSIVE_LOCK_STOP = .0005
RUNNER_TRAIL = .0005

@njit
def micro_stop_multiplier(mean_cost_pct, samples):
    if samples < MICRO_COST_WINDOW:
        return MICRO_WARMUP_MULT
    return min(0.20, max(0.05, 0.05 + 10.0 * mean_cost_pct))

@njit
def simulated_roundtrip_cost_pct(entry, fill, qty, entryfee, exitfee, entry_slip, exit_slip, side):
    # Recover the unadjusted reference prices; exclude market movement.
    entry_ref = entry / (1 + side * entry_slip)
    exit_ref = fill / (1 - side * exit_slip)
    return 100 * (qty * side * (entry-entry_ref + exit_ref-fill) + entryfee + exitfee) / (qty * entry)


@njit
def true_range(high, low, previous_close):
    return max(high-low, abs(high-previous_close), abs(low-previous_close))

@njit
def tr_levels(entry, side, distance, target_fraction=TR_TARGET_FRACTION):
    return entry-side*distance, entry*(1+side*target_fraction)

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
             capital,risk,buffer,rr,trail_n,delay_entry,legacy_fills,entry_mask=None):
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
        if entry_mask is not None and not entry_mask[j]:
            pending=0; watch=0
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
def backtest_tr(a,b,sig,lo,hi,tf,entry_slip,exit_slip,fee,capital,risk,delayed=True,entry_filter=True,hybrid=False,atr5_only=False,close_entry=False,target_fraction=TR_TARGET_FRACTION,adaptive_micro=False,ladder_profile=0,max_drawdown=0.,entry_mask=None):
    """TR Scalping, Profit Only. With delayed=True, triggers fill next minute open
    on BOTH sides. This is a coarse stress test, not a 300 ms/1 s fill model.
    With delayed=False, OHLC touch proxy (stop first on ambiguous candles).
    """
    eq=capital; peak=eq; dd=0.; side=0; qty=0.; entry=0.; stop=0.; tp=0.
    watch=0; level=0.; distance=0.; pending=0; p_dist=0.; p_signal=0.; p_limit=0.; entry_limit=0.; exit_pending=False
    n=0; wins=0; gp=0.; gl=0.; orders=0; entj=0; duration=0.; entryfee=0.
    costs=np.zeros(MICRO_COST_WINDOW); cost_count=0; cost_sum=0.
    initial_qty=0.; exit_gross=0.; exit_fees=0.; exit_value=0.; stage=0; runner_peak=0.; pending_to=-1; halted=False
    for j in range(len(a)):
        o,h,l,c=a[j]; k=j//tf-1; new=False
        if j%tf==0:
            if side!=0 and not ladder_profile and not exit_pending and k>=0 and side*(b[k,3]-entry)>=0:
                stop=max(stop,b[k,2]) if side==1 else min(stop,b[k,1])
            watch=0
            if not halted and side==0 and pending==0 and k>=(5 if hybrid or atr5_only else 2) and sig[k]!=0:
                entry_limit=tr_stop_distance(b[k,1],b[k,2],b[k-1,3])
                distance=entry_limit
                if hybrid or atr5_only:
                    distance=TR_STOP_MULT*atr5_at(b,k)
                    if hybrid:
                        distance=max(entry_limit,distance)
                if adaptive_micro:
                    distance=max(true_range(b[k,1],b[k,2],b[k-1,3]),atr5_at(b,k))*micro_stop_multiplier(cost_sum/max(1,min(cost_count,MICRO_COST_WINDOW)),cost_count)
                if distance>0:
                    watch=sig[k]; level=b[k,3] if close_entry else (hi[k] if watch==1 else lo[k])
        # An exit triggered on a previous minute executes before this minute's prices.
        if side!=0 and exit_pending:
            x=o; to_stage=pending_to; take=qty
            if to_stage>=0 and not halted:
                take=min(qty,initial_qty*sum(LADDER_WEIGHTS[ladder_profile-1,stage:to_stage]))
            else: to_stage=-1
            fill=x*(1-side*exit_slip); exitfee=take*fill*fee
            gross=side*take*(fill-entry); eq+=gross-exitfee
            exit_gross+=gross; exit_fees+=exitfee; exit_value+=take*fill; qty=max(0.,qty-take)
            if to_stage>=0:
                stage=to_stage
                lock_fraction=AGGRESSIVE_STOPS[stage-1] if ladder_profile==3 else LADDER_STOPS[stage-1]
                stop=max(stop,entry*(1+lock_fraction)) if side==1 else min(stop,entry*(1-lock_fraction))
                runner_peak=LADDER_TARGETS[stage-1]
            if qty<=initial_qty*1e-10:
                pnl=exit_gross-exit_fees-entryfee; n+=1; duration+=j-entj+1
                if adaptive_micro:
                    sample=simulated_roundtrip_cost_pct(entry,exit_value/initial_qty,initial_qty,entryfee,exit_fees,entry_slip,exit_slip,side)
                    idx=cost_count%MICRO_COST_WINDOW
                    cost_sum+=sample-costs[idx]; costs[idx]=sample; cost_count+=1
                if pnl>0: wins+=1; gp+=pnl
                else: gl-=pnl
                side=0; qty=0.
            exit_pending=False; pending_to=-1
        if halted:
            pending=0; watch=0
        s=0; raw=0.; dist=0.; signal_price=0.; limit=0.
        if entry_mask is not None and not entry_mask[j]:
            pending=0; watch=0
        if side==0 and pending!=0:
            s=pending; raw=o*(1+s*entry_slip); dist=p_dist; signal_price=p_signal; limit=p_limit; pending=0
        if side==0 and s==0 and watch!=0:
            if close_entry or (watch==1 and h>=level) or (watch==-1 and l<=level):
                orders+=1; w=watch; watch=0
                signal_price=level if close_entry else (max(o,level) if w==1 else min(o,level))
                if close_entry:
                    s=w; raw=o*(1+s*entry_slip); dist=distance; limit=entry_limit
                elif delayed:
                    if j+1<len(a): pending=w; p_dist=distance; p_signal=signal_price; p_limit=entry_limit
                else:
                    s=w; raw=signal_price*(1+s*entry_slip); dist=distance; limit=entry_limit
        if s!=0:
            if eq>0 and dist>0 and raw>0 and (not entry_filter or tr_entry_allowed(raw,s,signal_price,limit)):
                side=s; entry=raw; stop,tp=tr_levels(entry,side,dist,target_fraction)
                if stop>0 and tp>0:
                    qty=min(eq/(entry*(1+fee)),eq*risk/dist)
                    entryfee=qty*entry*fee; eq-=entryfee; entj=j; new=True
                    initial_qty=qty; exit_gross=exit_fees=exit_value=0.; stage=1 if ladder_profile==3 else 0; runner_peak=0.
                else: side=0
            watch=0
        if side!=0:
            x=0.; to_stage=-1; take=qty
            # Old stop first if both stop and profit touched. No intrabar trailing lookahead.
            if side==1:
                if (not new or delayed) and o<=stop: x=o
                elif l<=stop: x=stop
            else:
                if (not new or delayed) and o>=stop: x=o
                elif h>=stop: x=stop
            if not ladder_profile:
                # Preserve original opening-gap target priority when stop not crossed at open.
                if side==1:
                    if (not new or delayed) and o>stop and o>=tp: x=o
                    elif x==0 and h>=tp: x=tp
                else:
                    if (not new or delayed) and o<stop and o<=tp: x=o
                    elif x==0 and l<=tp: x=tp
            elif x==0 and stage<5:
                favorable=h if side==1 else l
                # Touch proxy: at most one ladder order per minute, like sequential live orders.
                if side*(favorable-entry*(1+side*LADDER_TARGETS[stage]))>=0:
                    to_stage=stage+1; take=min(qty,initial_qty*LADDER_WEIGHTS[ladder_profile-1,stage]); x=entry*(1+side*LADDER_TARGETS[stage])
                    if not new or delayed:
                        if side*(o-x)>0: x=o
            if j==len(a)-1:
                if ladder_profile or delayed or x==0: x=c; take=qty; to_stage=-1
            elif delayed and x>0: exit_pending=True; pending_to=to_stage; x=0.
            if x>0:
                fill=x*(1-side*exit_slip); exitfee=take*fill*fee
                gross=side*take*(fill-entry); eq+=gross-exitfee
                exit_gross+=gross; exit_fees+=exitfee; exit_value+=take*fill; qty=max(0.,qty-take)
                if to_stage>=0:
                    stage=to_stage
                    lock_fraction=AGGRESSIVE_STOPS[stage-1] if ladder_profile==3 else LADDER_STOPS[stage-1]
                    stop=max(stop,entry*(1+lock_fraction)) if side==1 else min(stop,entry*(1-lock_fraction))
                    runner_peak=LADDER_TARGETS[stage-1]
                if qty<=initial_qty*1e-10:
                    pnl=exit_gross-exit_fees-entryfee; n+=1; duration+=j-entj+1
                    if adaptive_micro:
                        sample=simulated_roundtrip_cost_pct(entry,exit_value/initial_qty,initial_qty,entryfee,exit_fees,entry_slip,exit_slip,side)
                        idx=cost_count%MICRO_COST_WINDOW
                        cost_sum+=sample-costs[idx]; costs[idx]=sample; cost_count+=1
                    if pnl>0: wins+=1; gp+=pnl
                    else: gl-=pnl
                    side=0; qty=0.
                exit_pending=False; pending_to=-1
            # Apply aggressive lock only after this minute; no intrabar stop lookahead.
            if side!=0 and ladder_profile==3 and side*((h if side==1 else l)-entry*(1+side*AGGRESSIVE_LOCK_TRIGGER))>=0:
                stop=max(stop,entry*(1+AGGRESSIVE_LOCK_STOP)) if side==1 else min(stop,entry*(1-AGGRESSIVE_LOCK_STOP))
            if side!=0 and ladder_profile and stage==5 and not exit_pending:
                # Update runner from the completed minute; usable on the next minute only.
                runner_peak=max(runner_peak,side*((h if side==1 else l)/entry-1))
                stop=max(stop,entry*(1+runner_peak-RUNNER_TRAIL)) if side==1 else min(stop,entry*(1-runner_peak+RUNNER_TRAIL))
        mark=eq if side==0 else eq+side*qty*(c*(1-side*exit_slip)-entry)-qty*c*fee
        peak=max(peak,mark); dd=max(dd,1-mark/peak)
        if max_drawdown>0 and dd>=max_drawdown:
            halted=True; pending=0; watch=0
            if side!=0: exit_pending=True; pending_to=-1
        if (halted and side==0) or eq<=0: break
    return eq,100*(eq/capital-1),100*dd,n,100*wins/max(n,1),gp/gl if gl>0 else math.inf,duration/max(n,1),orders,gp/max(1,wins),gl/max(1,n-wins),wins,halted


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
