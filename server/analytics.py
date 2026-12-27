"""Read-only research metrics; no signal, order or risk decisions depend on them."""
from collections import deque, Counter, defaultdict
from session import group_matches, strip_session, entry_allowed
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import csv, io, json, math, sqlite3
from contextlib import closing

MINUTE=60000
SLOPE_BARS=5
SLOPE_THRESHOLD=.02  # percentage points over five completed timeframe bars
DIST_THRESHOLD=.03
MULTI_TF='1m_ma'
MA_PERIODS=(20,50,100)
MULTI_FIELDS=tuple(f'ma{n}' for n in MA_PERIODS)+tuple(f'ma{n}_slope_pct' for n in MA_PERIODS)+tuple(f'price_distance_ma{n}_pct' for n in MA_PERIODS)+('ma20_vs_ma50_pct','ma50_vs_ma100_pct','ma_spread_pct','close','atr14_pct')
MULTI_MEANS=tuple(f'{stage}_{field}' for stage in ('entry','exit') for field in MULTI_FIELDS)


def multi_regime(closes, slopes, max_spread, asof, atr):
    """Classify one contiguous closed-minute suffix; units are percent, not fractions."""
    d=dict(regime='unknown',bars=len(closes),asof_ms=asof,
           slope_thresholds_pct={str(n):t for n,t in zip(MA_PERIODS,slopes)},
           sideways_spread_threshold_pct=max_spread, slope_bars=SLOPE_BARS,
           model='sma20_50_100_v1', **dict.fromkeys(MULTI_FIELDS))
    if not closes: return d
    price=closes[-1]; d.update(close=price,atr14_pct=atr)
    for n in MA_PERIODS:
        if len(closes)>=n:
            ma=sum(closes[-n:])/n
            d[f'ma{n}']=ma;d[f'price_distance_ma{n}_pct']=100*(price-ma)/ma
            if len(closes)>=n+SLOPE_BARS:
                old=sum(closes[-n-SLOPE_BARS:-SLOPE_BARS])/n
                d[f'ma{n}_slope_pct']=100*(ma-old)/old
    a,b,c=(d[f'ma{n}'] for n in MA_PERIODS)
    if a is not None and b is not None: d['ma20_vs_ma50_pct']=100*(a-b)/b
    if b is not None and c is not None:
        d['ma50_vs_ma100_pct']=100*(b-c)/c
        d['ma_spread_pct']=100*(max(a,b,c)-min(a,b,c))/c
    if len(closes)<100+SLOPE_BARS: return d
    directions=[1 if d[f'ma{n}_slope_pct']>=t else -1 if d[f'ma{n}_slope_pct']<=-t else 0 for n,t in zip(MA_PERIODS,slopes)]
    if directions==[0,0,0] and d['ma_spread_pct']<max_spread: r='sideways'
    elif a>b>c and directions[-1]==1: r='strong_bullish' if price>a and directions==[1,1,1] else 'bullish'
    elif a<b<c and directions[-1]==-1: r='strong_bearish' if price<a and directions==[-1,-1,-1] else 'bearish'
    else: r='transition'
    d['regime']=r
    return d

class MarketRegime:
    def __init__(self, rows=(), slopes=(.030,.020,.010), max_spread=.10):
        if len(slopes)!=3 or not all(math.isfinite(t) and t>0 for t in (*slopes,max_spread)):
            raise ValueError('MA thresholds must be three finite positive slope thresholds and a positive spread threshold')
        self.slopes=tuple(slopes); self.max_spread=max_spread
        self.rows=deque(maxlen=1600)
        self.current=self.calculate()
        for row in rows:
            self.append(row, refresh=False)
        self.current=self.calculate()
    def append(self,row,refresh=True):
        row=tuple(row)
        if self.rows and row[0]<=self.rows[-1][0]: return
        self.rows.append(row)
        if refresh: self.current=self.calculate()
    def calculate(self):
        result={}
        for tf in ((1,2,3,5,15) if any(__import__('os').getenv(v)=='1' for v in ('LIGHTERBOT_V334','LIGHTERBOT_V335')) else (1,3,5,15)):
            width=tf*MINUTE; groups=[]; buf=[]
            for row in self.rows:
                if buf and row[0]//width!=buf[-1][0]//width:
                    if len(buf)==tf and buf[0][0]%width==0 and buf[-1][0]-buf[0][0]==width-MINUTE:
                        groups.append((buf[0][0],buf[0][1],max(x[2] for x in buf),min(x[3] for x in buf),buf[-1][4]))
                    buf=[]
                buf.append(row)
            if buf and len(buf)==tf and buf[0][0]%width==0 and buf[-1][0]-buf[0][0]==width-MINUTE:
                groups.append((buf[0][0],buf[0][1],max(x[2] for x in buf),min(x[3] for x in buf),buf[-1][4]))
            # Require a contiguous trailing window; never silently bridge gaps.
            suffix=[]
            for g in reversed(groups):
                if suffix and suffix[-1][0]-g[0]!=width: break
                suffix.append(g)
            g=list(reversed(suffix)); n=len(g)
            d=dict(regime='unknown',ma100=None,slope_pct=None,distance_pct=None,atr14_pct=None,bars=n,asof_ms=g[-1][0]+width if g else None)
            if n>=15:
                tr=[max(g[i][2]-g[i][3],abs(g[i][2]-g[i-1][4]),abs(g[i][3]-g[i-1][4])) for i in range(n-14,n)]
                d['atr14_pct']=100*sum(tr)/14/g[-1][4]
            if n>=100+SLOPE_BARS:
                ma=sum(x[4] for x in g[-100:])/100; old=sum(x[4] for x in g[-105:-5])/100
                slope=100*(ma/old-1); dist=100*(g[-1][4]/ma-1)
                regime=('sideways' if abs(slope)<SLOPE_THRESHOLD else 'bullish' if slope>=SLOPE_THRESHOLD and dist>=DIST_THRESHOLD else 'bearish' if slope<=-SLOPE_THRESHOLD and dist<=-DIST_THRESHOLD else 'transition')
                d.update(regime=regime,ma100=ma,slope_pct=slope,distance_pct=dist)
            result[str(tf)+'m']=d
            result[f'{tf}m_ma']=multi_regime([x[4] for x in g],self.slopes,self.max_spread,d['asof_ms'],d['atr14_pct'])
        return result
    def snapshot(self,now):
        result={k:dict(v) for k,v in self.current.items()}
        for k,v in result.items():
            if v['asof_ms'] is None or not 0<=now-v['asof_ms']<=int(k.split('m')[0])*MINUTE+10000:
                if k.endswith('_ma'): v.update(dict.fromkeys(MULTI_FIELDS));v['regime']='unknown'
                else: v.update(regime='unknown',ma100=None,slope_pct=None,distance_pct=None,atr14_pct=None)
        return result


def exit_attempt(p,q,now,bid,ask,qt,requested,available,filled,price=None,reason=None):
    """One observation of an eligible simulated exit. Keep bounded counters per order."""
    s=p['side']; best=bid if s==1 else ask
    a=q.setdefault('exit_diag',dict(attempts=0,failed_attempts=0,partial_fills=0,failure_reasons={}))
    a['attempts']+=1
    if filled<=0:
        a['failed_attempts']+=1; reason=reason or 'no_fillable_liquidity'
        a['failure_reasons'][reason]=a['failure_reasons'].get(reason,0)+1
    elif filled+1e-12<requested: a['partial_fills']+=1
    total=p.setdefault('exit_diagnostics',dict(attempts=0,failed_attempts=0,partial_fills=0,failure_reasons={}))
    total['attempts']+=1
    if filled<=0:
        total['failed_attempts']+=1
        total['failure_reasons'][reason]=total['failure_reasons'].get(reason,0)+1
    elif filled+1e-12<requested: total['partial_fills']+=1
    return dict(side='long' if s==1 else 'short',action='sell' if s==1 else 'buy',entry_ms=p['entry_ms'],signal_ms=q['signal_ms'],delay_ms=now-q['signal_ms'],quote_ms=qt,quote_age_ms=now-qt,spread_pct=100*(ask-bid)/((ask+bid)/2),requested_qty_btc=requested,available_qty_btc=available,filled_qty_btc=filled,fill_price=price,slippage_pct=100*s*(best-price)/best if price is not None else None,signal_slippage_pct=100*s*(q['signal_price']-price)/q['signal_price'] if price is not None and q['signal_price'] else None,stop_overshoot_pct=max(0.,100*s*(p['stop']-price)/p['stop']) if price is not None and q['reason']=='stop' and p['stop']>0 else None,reason=q['reason'],order_diagnostics={**a,'failure_reasons':dict(a['failure_reasons'])})


def side_of(p):
    s=p.get('side')
    return 'long' if s in (1,'long') else 'short' if s in (-1,'short') else 'unknown'

def group_of(mode):
    mode=strip_session(mode)
    return 'long' if mode.endswith('_long_only') else 'short' if mode.endswith('_short_only') else 'both'

def analytics(dbpath, start, end, bucket, mode, direction, group, tf, breakdown='timeline',combine=False):
    """Single SQLite read snapshot, bounded date window; stream rows, not entire history."""
    tz=ZoneInfo('Europe/Tallinn'); accum={}; reasons=Counter(); old=0
    def slot(ts,regime='unknown'):
        d=datetime.fromtimestamp(ts/1000,tz=tz)
        if breakdown=='hour_of_day': return f'{d.hour:02}:00'
        if breakdown=='weekday_hour': return f'{d.weekday()+1} {d.hour:02}:00'
        if breakdown=='regime': return regime
        if breakdown=='session':
            if entry_allowed(ts):return 'USA'
            from v319 import japan_allowed
            if japan_allowed(ts):return 'Japan'
            if 0<=d.hour<5:return 'Night (Tallinn 00-05)'
            eu=datetime.fromtimestamp(ts/1000,ZoneInfo('Europe/London'))
            if eu.weekday()<5 and 8<=eu.hour<16:return 'Europe (London 08-16)'
            return 'Other'
        return d.replace(minute=(d.minute//bucket)*bucket,second=0,microsecond=0).isoformat()
    def eligible(m,s): return (mode=='all' or mode==m) and (direction=='all' or direction==s) and group_matches(m,group)
    def get(ts,m,s,regime='unknown'):
        key=(slot(ts,regime),'combined' if combine else m,s)
        if key not in accum:
            accum[key]=dict(bucket=key[0],mode=key[1],side=s,entries=0,completed=0,wins=0,pnl=0.,gross_profit=0.,gross_loss=0.,entry_fills=0,rejected=0,buy_rejected=0,sell_rejected=0,buy_failed_exits=0,sell_failed_exits=0,buy_fills=0,sell_fills=0,exit_fills=0,exit_orders_failed_attempts=0,exit_orders_attempts=0,partial_exit_fills=0,diagnostic_trades=0,entry_delay_sum=0.,entry_delay_n=0,exit_delay_sum=0.,exit_delay_n=0,exit_spread_sum=0.,exit_spread_n=0,exit_slippage_sum=0.,exit_slippage_n=0,exit_quote_age_sum=0.,exit_quote_age_n=0,stop_overshoot_sum=0.,stop_overshoot_n=0,entry_spread_sum=0.,entry_spread_n=0,entry_slippage_sum=0.,entry_slippage_n=0,entry_quote_age_sum=0.,entry_quote_age_n=0,exit_available_qty_sum=0.,exit_available_qty_n=0,exit_requested_qty_sum=0.,exit_requested_qty_n=0,exit_fill_delay_sum=0.,exit_fill_delay_n=0)
            for name in MULTI_MEANS:
                accum[key][name+'_sum']=0.;accum[key][name+'_n']=0
        return accum[key]
    def sample(r,name,v):
        if isinstance(v,(int,float)) and math.isfinite(v): r[name+'_sum']+=v;r[name+'_n']+=1
    def regime_of(p,k): return (p.get(k) or {}).get(tf,{}).get('regime','unknown')
    with closing(sqlite3.connect(dbpath,timeout=5)) as db:
        db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
        mode_sql='' if mode=='all' else ' AND mode=?'; mode_args=() if mode=='all' else (mode,)
        trade_sides={}
        for m,payload in db.execute('SELECT mode,payload FROM trades WHERE (CAST(json_extract(payload,\'$.exit_ms\') AS INTEGER)>=? AND CAST(json_extract(payload,\'$.exit_ms\') AS INTEGER)<? OR CAST(json_extract(payload,\'$.entry_ms\') AS INTEGER)>=? AND CAST(json_extract(payload,\'$.entry_ms\') AS INTEGER)<?)'+mode_sql,(start,end,start,end,*mode_args)):
            p=json.loads(payload);s=side_of(p)
            if p.get('entry_ms') is not None and 'exit_diagnostics' not in p: trade_sides[(m,p['entry_ms'])]=s
            if not eligible(m,s): continue
            en=p.get('entry_ms');ex=p.get('exit_ms');rg=regime_of(p,'entry_regime')
            if en is not None and start<=en<end:
                r=get(en,m,s,rg);r['entries']+=1;sample(r,'entry_delay',p.get('entry_delay_ms'))
            if ex is not None and start<=ex<end:
                r=get(en if breakdown=='session' and en is not None else ex,m,s,rg);v=p['pnl'];r['completed']+=1;r['wins']+=v>0;r['pnl']+=v;r['gross_profit']+=max(0,v);r['gross_loss']+=max(0,-v);sample(r,'exit_delay',p.get('exit_delay_ms'))
                notional=(p.get('initial_qty') or p.get('qty') or 0)*(p.get('entry') or 0)
                if notional>0 and math.isfinite(notional):
                    ret=100*v/notional;n=r.get('ret_n',0)+1;mean=r.get('ret_mean',0.);delta=ret-mean;mean+=delta/n;r.update(ret_n=n,ret_mean=mean,ret_m2=r.get('ret_m2',0.)+delta*(ret-mean))
                if en is not None and ex>=en:
                    r['hold_n']=r.get('hold_n',0)+1;r['hold_sum']=r.get('hold_sum',0.)+(ex-en)/60000
                for stage in ('entry','exit'):
                    values=(p.get(stage+'_regime') or {}).get(tf if tf.endswith('_ma') else MULTI_TF,{})
                    for field in MULTI_FIELDS: sample(r,stage+'_'+field,values.get(field))
                d=p.get('exit_diagnostics')
                if d is not None:
                    r['diagnostic_trades']+=1;r['exit_orders_attempts']+=d['attempts'];r['exit_orders_failed_attempts']+=d['failed_attempts']
                    if s=='long': r['sell_failed_exits']+=d['failed_attempts']
                    elif s=='short': r['buy_failed_exits']+=d['failed_attempts']
                    for k,n in d['failure_reasons'].items(): reasons['exit:'+k]+=n
                else: old+=1
        for table in ('execution_events','rejected_trades'):
            for m,ts,payload in db.execute('SELECT mode,ts,payload FROM '+table+' WHERE ts>=? AND ts<?'+mode_sql,(start,end,*mode_args)):
                p=json.loads(payload); event=p.get('event'); pos=p.get('position') or p.get('trade') or {};s=side_of(p)
                if s=='unknown': s=side_of(pos)
                if s=='unknown': s=trade_sides.get((m,p.get('entry_ms')), 'unknown')
                if not eligible(m,s): continue
                if table=='rejected_trades':
                    r=get(ts,m,s,regime_of(p,'regime'));r['rejected']+=1
                    if s=='long':r['buy_rejected']+=1
                    elif s=='short':r['sell_rejected']+=1
                    for reason in p.get('reasons') or [p.get('reason','unknown')]: reasons['entry:'+reason]+=1
                elif event in ('entry','exit','partial_exit','ladder_exit'):
                    rg=regime_of(p,'entry_regime')
                    r=get(ts,m,s,rg)
                    if event=='entry':
                        r['entry_fills']+=1
                        for k,field in (('entry_spread','spread_pct'),('entry_slippage','slippage_pct'),('entry_quote_age','quote_age_ms')): sample(r,k,p.get(field))
                        if p.get('slippage_pct') is None and s!='unknown' and p.get('candidate_fill') is not None:
                            best=p.get('ask' if s=='long' else 'bid')
                            if best: sample(r,'entry_slippage',(1 if s=='long' else -1)*100*(p['candidate_fill']-best)/best)
                    else:
                        r['exit_fills']+=1;r['partial_exit_fills']+=event in ('partial_exit','ladder_exit')
                        for k,field in (('exit_available_qty','available_qty_btc'),('exit_requested_qty','requested_qty_btc'),('exit_fill_delay','delay_ms')): sample(r,k,p.get(field))
                        for k in ('spread','slippage','quote_age','stop_overshoot'): sample(r,'exit_'+k if k!='stop_overshoot' else k,p.get({'spread':'spread_pct','slippage':'slippage_pct','quote_age':'quote_age_ms','stop_overshoot':'stop_overshoot_pct'}[k]))
                    if s!='unknown': r['buy_fills']+= (s=='long')==(event=='entry');r['sell_fills']+= (s=='short')==(event=='entry')
        db.rollback()
    rows=[]
    for r in accum.values():
        r['win_pct']=100*r['wins']/r['completed'] if r['completed'] else None
        r['trade_volatility_pct']=math.sqrt(max(0.,r.get('ret_m2',0.)/r['ret_n'])) if r.get('ret_n',0)>=2 else None
        r['avg_hold_min']=r.get('hold_sum',0.)/r['hold_n'] if r.get('hold_n',0) else None
        for k in ('ret_n','ret_mean','ret_m2','hold_n','hold_sum'):r.pop(k,None)
        r['profit_factor']=r['gross_profit']/r['gross_loss'] if r['gross_loss'] else None
        denom=r['entry_fills']+r['rejected'];r['entry_attempts']=denom;r['entry_reject_pct']=100*r['rejected']/denom if denom else None
        for name in ('entry_delay','exit_delay','exit_spread','exit_slippage','exit_quote_age','stop_overshoot','entry_spread','entry_slippage','entry_quote_age','exit_available_qty','exit_requested_qty','exit_fill_delay')+MULTI_MEANS:
            total=r.pop(name+'_sum'); r[name+'_mean']=total/r[name+'_n'] if r[name+'_n'] else None
        rows.append(r)
    return dict(rows=sorted(rows,key=lambda r:(r['bucket'],r['mode'],r['side'])),failure_reasons=dict(reasons),legacy_completed_without_exit_diagnostics=old,timezone='Europe/Tallinn',breakdown=breakdown,notes='Combined modes are correlated independent simulations, not a portfolio. Completed P&L selected by exit time and grouped by entry regime; session breakdown uses entry time for completed trades and event time for individual executions. Session priority: NYSE USA window, Japan weekdays 09:00–15:30 JST including lunch, Tallinn 00:00–05:00, London weekdays 08:00–16:00, other. Entry counts from completed trades only; entry_fills and entry_attempts (fills + rejected, excluding cancelled signals) from audit. Exit attempts per completed position, counted in final exit bucket; partial exit fills are execution events. Audit survives Reset; legacy exit sides may be unknown. Missing values are not zero. MA20/50/100 averages use completed positions, grouped by the selected entry regime and exit-time bucket; raw entry/exit values are in trade JSON. 1m_ma, 3m_ma, 5m_ma and 15m_ma are seven-state classifiers; older trades without a selected model stay unknown.')

def to_csv(rows):
    if not rows:return 'bucket,mode,side\n'
    out=io.StringIO();w=csv.DictWriter(out,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows);return out.getvalue()
