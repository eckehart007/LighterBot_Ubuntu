"""V1.3.21 paper-only session switching and closed-candle MACD.
One account owns the position; adapters never independently trade.
"""
from dataclasses import dataclass, replace
from depth import DepthPaper
from paper import Paper
from v319 import FilteredDepth, PatternSpec, _FIELDS, long_flags
from session import entry_allowed, NY, HOLIDAYS
from datetime import datetime
from zoneinfo import ZoneInfo
import math
from statistics import fmean, pstdev
from capital_plan import CapitalPlan, MODES as CAPITAL_MODES
from hourly_regime import hourly

ALL=(1,-1,2,-2,3,-3)
NO_STAR=(1,2,-2,3,-3)
SELECTED=(3,-3,-1,1,-5,6)
PREFIX='Profit Depth + MACD Confirmation'
OUT_NAME=PREFIX+' – Excluding USA – No Shooting Star – 3m'
@dataclass(frozen=True)
class Leg:
    source:str='profit_depth'
    tf:int=3
    session:str='outside'
    side:int=0
    patterns:tuple=()
    macd:str='confirmation'
    signal:str='pattern'
    rr:float|None=None

@dataclass(frozen=True)
class Candidate:
    name:str
    legs:tuple
    rank:int=0

SPECS={}
def add(key,name,legs,rank=0):
    SPECS['v321_'+key]=Candidate(name,tuple(legs),rank)
out=Leg(patterns=NO_STAR)
add('main01_excluding_usa_3m',PREFIX+' – Excluding USA – 3m',[Leg(patterns=ALL)],1)
add('main02_usa_shooting_star_only_3m',PREFIX+' – USA Shooting Star Only – 3m',[Leg(patterns=ALL),Leg(session='usa',patterns=(-1,),side=-1)],2)
add('main03_excluding_usa_no_shooting_star_3m',OUT_NAME,[out],3)
for i,key,name,source,side,patterns in [
 (4,'selected','Selected Candlestick Patterns Close – 1m – USA','all_patterns_close_depth',0,SELECTED),
 (5,'hybrid','Pattern Close Hybrid Depth – 1m – USA','pattern_close_hybrid_depth',0,()),
 (6,'all_close_long','All Patterns Close Depth – USA Long – 1m','all_patterns_close_depth',1,()),
 (7,'aggressive_long','All Patterns Close Aggressive Depth – USA Long – 1m','all_patterns_close_aggressive_depth',1,()),
 (8,'profit_long','Profit Depth – USA Long – 1m','profit_depth',1,())]:
    add(f'main{i:02d}_{key}_1m',OUT_NAME+' & '+name,[out,Leg(source,1,'usa',side,patterns,'none')],i)
add('main09_macd_long_5m',OUT_NAME+' & '+PREFIX+' – USA Long – 5m',[out,Leg(tf=5,session='usa',side=1)],9)
# Stable new IDs; original nine MAIN and research IDs are unchanged.
FILTERS={}
for rank,a,c,e in [(10,1.,None,None),(11,1.,60,None),(12,1.,None,.20),(13,1.,None,.30),(14,1.,60,.20),(15,1.,60,.30),(16,.90,60,.20)]:
    key=f'main{rank:02d}_hourly_regime_3m'
    suffix=f' – ATR14 1h ≥ {a:.2f}%' + (f' / CHOP14 ≤ {c}' if c is not None else '') + (f' / ER14 ≥ {e:.2f}' if e is not None else '')
    add(key,OUT_NAME+suffix,[out],rank)
    FILTERS['v321_'+key]=(a,c,e)
for tf,kind in [(3,'confirmation'),(3,'zero'),(3,'exit'),(3,'combined'),(5,'exit')]:
    title={'confirmation':'Confirmation','zero':'Zero Filter','exit':'Exit','combined':'Combined'}[kind]
    add(f'profit_depth_macd_{kind}_{tf}m',f'Profit Depth + MACD {title} – {tf}m',[Leg(tf=tf,session='continuous',macd=kind)])
# Separate research accounts; the EMA protective stop is explicit and not a MAIN change.
add('ema9_20_macd_exit_15m','EMA9/20 + MACD Exit – 15m',[Leg(tf=15,session='continuous',side=-1,macd='exit',signal='ema_cross')])
add('ema9_20_pullback_macd_5m','EMA9/20 Pullback + MACD – 5m',[Leg(tf=5,session='continuous',side=-1,macd='exit',signal='ema_pullback')])
# Keep all existing v321 IDs stable. New accounts own all three legs.
USA_COMBOS={}
for rank,rr in ((17,.5),(18,.25)):
    key=f'main{rank:02d}_main16_usa_3m'
    add(key,f'MAIN 16 + USA {"A" if rank==17 else "B"} – EMA Short 3m / Bollinger 5m TP {rr:g}×SL',
        [out,Leg(tf=3,session='usa',side=-1,macd='none',signal='ema_pattern',rr=2.),
         Leg(tf=5,session='usa',macd='none',signal='bollinger',rr=rr)],rank)
    USA_COMBOS['v321_'+key]=rr
# MAIN19–22 use identical original USA legs; add one mutually exclusive outside leg.
LOW_VOL_COMBOS={}
for rank,parent_rank,rr in ((19,17,.5),(20,17,.25),(21,18,.5),(22,18,.25)):
    parent=f'v321_main{parent_rank:02d}_main16_usa_3m'
    key=f'main{rank:02d}_main{parent_rank}_low_vol_2m'
    add(key,f'MAIN {parent_rank} + Low Volatility Long 2m (TP {rr:g}×SL)',
        SPECS[parent].legs+(Leg(tf=2,side=1,patterns=NO_STAR,rr=rr),),rank)
    LOW_VOL_COMBOS['v321_'+key]=rr
    USA_COMBOS['v321_'+key]=USA_COMBOS[parent]
# V327: independent SMA accounts and capped copies. Existing IDs and legs stay unchanged.
SMA_COMBOS={}
ATR_CAPS={}
TALLINN=ZoneInfo('Europe/Tallinn')
for rank,cap,weekdays in ((23,1.6,True),(24,2.,True),(25,1.6,False),(26,2.,False)):
    key=f'main{rank:02d}_sma_v31_5m'
    add(key,f'SMA V3.1 5m L+S – ATR 1–{cap:g}% – {"Weekdays" if weekdays else "24/7"}',
        [Leg(tf=5,session='outside',macd='none',signal='sma_v31',rr=2.),Leg(tf=5,session='usa',macd='none',signal='sma_v31',rr=2.)],rank)
    SMA_COMBOS['v321_'+key]=(cap,weekdays)
for rank,parent_rank in enumerate(range(16,23),27):
    parent=next(m for m,s in SPECS.items() if s.rank==parent_rank)
    key=f'main{rank:02d}_main{parent_rank}_atr_max2'
    add(key,f'MAIN {parent_rank} + ATR max 2% – '+SPECS[parent].name,SPECS[parent].legs,rank)
    mode='v321_'+key;ATR_CAPS[mode]=2.
    if parent in FILTERS:FILTERS[mode]=FILTERS[parent]
    if parent in USA_COMBOS:USA_COMBOS[mode]=USA_COMBOS[parent]
    if parent in LOW_VOL_COMBOS:LOW_VOL_COMBOS[mode]=LOW_VOL_COMBOS[parent]

# Separate paper accounts. Rank controls display order only.
ALWAYS_328={}
EXTRA_50B=(-15,-14,-12,-4,4,5,7,11,13,16,17)
for family,frames328 in (('50b',(1,2,3)),('49',(1,2,3,5))):
    for tf328 in frames328:
        key328=f'main{family}_always_depth_{tf328}m'
        label328='MAIN 50B · Always Depth · 17 patterns' if family=='50b' else 'MAIN 49 · Always Depth · Original 6'
        add(key328,f'{label328} · {tf328}m',[Leg('always_depth',tf328,'continuous',macd='none',rr=7.)],34+len(ALWAYS_328))
        ALWAYS_328['v321_'+key328]=family
import study335 as study
for key,trial in study.TESTS.items():
    specs=[]
    for opt in trial['legs']:
        raw=dict(opt['leg'])
        raw['patterns']=tuple(raw.get('patterns',()))
        specs.append(Leg(**raw))
    SPECS[key]=Candidate(trial['name'],tuple(specs),0 if trial.get('trend') or trial.get('pd_pair') else 41+sum(1 for m in SPECS if m in study.TESTS and SPECS[m].rank))
MAIN_MODES=tuple(m for m,s in SPECS.items() if s.rank)
NEW_MODES=tuple(SPECS)

def metadata(mode):
    s=SPECS[mode]
    if mode in study.TESTS:
        sessions={l.session for l in s.legs if study.TESTS[mode].get('session','both') in ('both',l.session)}
        return s.legs[0].tf,('usa' if sessions=={'usa'} else 'excluding_usa' if sessions=={'outside'} else 'continuous'),({-1:'short',0:'both',1:'long'}[s.legs[0].side] if len(s.legs)==1 else 'both')
    return s.legs[0].tf,('continuous' if len(s.legs)>1 or s.legs[0].session=='continuous' else 'excluding_usa'),({-1:'short',0:'both',1:'long'}[s.legs[0].side] if len(s.legs)==1 else 'both')

def label(mode):return SPECS[mode].name

def macd_hist_pair(bars,periods=(12,26,9)):
    """Standard EMA 12/26/9, seeded by SMA, >=35 fully closed bars."""
    fast_n,slow_n,sig_n=periods
    if len(bars)<slow_n+sig_n:return None
    c=[float(b[3]) for b in bars]
    def ema(values,n):
        a=sum(values[:n])/n;out=[a];k=2/(n+1)
        for v in values[n:]:a+=k*(v-a);out.append(a)
        return out
    fast=ema(c,fast_n)[slow_n-fast_n:];slow=ema(c,slow_n)
    line=[a-b for a,b in zip(fast,slow)];sig=ema(line,sig_n)
    hist=[a-b for a,b in zip(line[sig_n-1:],sig)]
    return hist[-2],hist[-1]

def allowed(session,now):
    return session=='continuous' or (datetime.fromtimestamp(now/1000,NY).year in HOLIDAYS and (entry_allowed(now) if session=='usa' else not entry_allowed(now)))

class SessionLeg(FilteredDepth):
    def __init__(self,mode,cfg,leg):
        self.leg_spec=leg
        super().__init__(mode,cfg,PatternSpec(leg.source,leg.tf,side=leg.side,patterns=leg.patterns))
        if ALWAYS_328.get(mode)=='50b':self.original_first_codes=EXTRA_50B
        if leg.patterns and leg.source in ('profit_depth','always_depth'):self.pattern_filter={x:'breakout' for x in leg.patterns}
        self.hist=None;self._hist_bars=None
        if leg.rr is not None:self.experiment['rr']=leg.rr
    @property
    def initial_equity(self):return getattr(self,'_account_initial',self.cfg.capital)
    def entry_capital(self):return min(self.balance,getattr(self,'_allocated',self.balance))
    def session_allows(self,now):return allowed(self.leg_spec.session,now)
    def refresh(self,frame):
        if self.leg_spec.macd!='none' and self._hist_bars is not frame.bars:
            self._hist_bars=frame.bars
            periods=getattr(self,'macd_periods',(12,26,9))
            key=('v321_macd',periods)
            if key not in frame.cache:frame.cache[key]=macd_hist_pair(frame.bars,periods)
            self.hist=frame.cache[key]
    def permits_entry(self,side,code=None):
        gate=getattr(self,'kl_gate',None)
        if gate is not None and not (self.pending and self.pending.get('kind')=='entry') and not gate(code):return False
        if not super().permits_entry(side,code):return False
        kind=self.leg_spec.macd
        if kind in ('confirmation','zero','combined'):
            if self.hist is None:return False
            prev,h=self.hist
            return side*(h if kind=='zero' else h-prev)>0
        return True
    def close_bar(self,bar,allow_entry=True,frame=None):
        super().close_bar(bar,allow_entry,frame)
        setting=getattr(self,'kl_setting',None)
        if self.watch and setting is not None and self.watch.get('signal_atr14'):
            sl,tp=setting(self.watch.get('pattern_code'));atr=self.watch['signal_atr14']
            self.watch.update(stop_distance=atr*sl,kl_sl_mult=sl,kl_tp_mult=tp)
        if self.watch and not self.permits_entry(self.watch['side'],self.watch.get('pattern_code')):
            self.watch=None
            if self.signal_event:
                self.signal_event['reason']='macd_warmup' if self.hist is None else 'macd_filter'
                self.signal_event.pop('candidate',None)
    def levels(self,fill,q):
        if 'kl_sl_mult' in q:
            s=q['side'];d=q['stop_distance'];return fill-s*d,fill+s*d*q['kl_tp_mult']/q['kl_sl_mult']
        return super().levels(fill,q)
    def quote_depth(self,*args,**kwargs):
        q=self.pending
        result=super().quote_depth(*args,**kwargs)
        if result and result.get('event')=='entry' and q and 'kl_sl_mult' in q:
            self.position.update(kl_sl_mult=q['kl_sl_mult'],kl_tp_mult=q['kl_tp_mult'])
        return result
    def tick(self,ts,price,now,frame=None):
        if frame is not None:self.refresh(frame)
        if frame is not None and frame.closed and self.position and self.hist is not None and self.leg_spec.macd in ('exit','combined'):
            prev,h=self.hist
            if self.position['side']*(h-prev)<0:self.promote_exit('macd_exit',now,price)
        return super().tick(ts,price,now,frame)

def ema_pair(bars,n):
    if len(bars)<n+1:return None
    c=[b[3] for b in bars];a=sum(c[:n])/n;k=2/(n+1);prev=a
    for v in c[n:]:prev=a;a+=k*(v-a)
    return prev,a

class EMALeg(SessionLeg):
    """Short-only closed-candle EMA research. Signal-candle high + buffer SL;
    no fixed TP, MACD reversal exit. Pullback = high touches EMA20, close below it.
    These precise stop/pullback definitions are explicit research assumptions.
    """
    def permits_entry(self,side,code=None):
        return side==-1 and self.hist is not None and (self.leg_spec.signal=='ema_cross' or self.hist[1]<self.hist[0])
    def levels(self,fill,q):return q['stop'],fill # depth validates a positive placeholder, removed immediately after fill
    def quote_depth(self,*args,**kwargs):
        result=super().quote_depth(*args,**kwargs)
        if result and result.get('event')=='entry':self.position['target']=None
        return result
    def tick(self,ts,price,now,frame=None):
        self.signal_event=None;self.last=price
        if frame is None:return None
        self.refresh(frame);self.bars=frame.bars;self.minute=frame.bucket;self.bar=frame.bar
        if self.position:
            if price>=self.position['stop']:self.promote_exit('stop',now,price)
            elif frame.closed and self.hist is not None and self.hist[1]>self.hist[0]:self.promote_exit('macd_exit',now,price)
            return frame.closed
        if not (frame.closed and self.enabled and not self.pending and not self.risk_halt and self.hist is not None):return frame.closed
        a=ema_pair(self.bars,9);b=ema_pair(self.bars,20)
        if a is None or b is None:return frame.closed
        bar=self.bars[-1]
        if self.leg_spec.signal=='ema_cross':signal=a[0]>=b[0] and a[1]<b[1]
        else:signal=a[1]<b[1] and bar[1]>=b[1] and bar[3]<b[1] and self.hist[1]<self.hist[0]
        if signal:
            name='EMA9/20 cross' if self.leg_spec.signal=='ema_cross' else 'EMA20 pullback'
            sid=f'{self.mode}:{frame.closed[0]}'
            self.pending=dict(kind='entry',side=-1,stop=bar[1]*(1+self.cfg.buffer_pct/100),pattern=name,signal_id=sid,signal_price=bar[3],signal_ms=now,due=now+self.cfg.latency_ms,entry_style='close')
            self.signal_event=dict(event='signal',reason='candidate',pattern=name,side='short',entry_style='close',timeframe=self.timeframe,signal_id=sid,candidate=dict(self.pending))
        return frame.closed

class EMAPatternLeg(SessionLeg):
    """Profit Depth pattern entries, EMA9<EMA20 on the closed 3m history."""
    def __init__(self,mode,cfg,leg):
        super().__init__(mode,cfg,leg)
        self.ema_side=0;self.ema_bars=None
        self.experiment['rr']=leg.rr
    def refresh(self,frame):
        super().refresh(frame)
        if self.ema_bars is not frame.bars:
            self.ema_bars=frame.bars
            key=('v323_ema9_20',)
            if key not in frame.cache:
                a=ema_pair(frame.bars,9);b=ema_pair(frame.bars,20)
                frame.cache[key]=0 if a is None or b is None else (1 if a[1]>b[1] else -1 if a[1]<b[1] else 0)
            self.ema_side=frame.cache[key]
    def permits_entry(self,side,code=None):
        return super().permits_entry(side,code) and self.ema_side==side==-1
    def close_bar(self,bar,allow_entry=True,frame=None):
        super().close_bar(bar,allow_entry,frame)
        if self.watch and not self.permits_entry(self.watch['side'],self.watch.get('pattern_code')):
            self.watch=None
            if self.signal_event:
                self.signal_event['reason']='ema_filter_or_warmup';self.signal_event.pop('candidate',None)


def bollinger_reversal(bars,sigma=2.):
    """Prior 20 closes (exclude signal bar), population stddev, 2 sigma.
    Signal candle touches outside band and closes strictly inside with matching body.
    Uses the bot's closed 5m trade candles (not a future or open candle).
    """
    if len(bars)<21:return None
    history=bars[-21:-1];o,h,l,c=map(float,bars[-1]);closes=[float(b[3]) for b in history]
    if not all(math.isfinite(v) and v>0 for v in [o,h,l,c,*closes]) or not l<=min(o,c)<=max(o,c)<=h:return None
    mid=fmean(closes);sd=pstdev(closes);lo=mid-sigma*sd;hi=mid+sigma*sd
    if sd<=0 or not lo<c<hi:return None
    long=l<=lo and c>o;short=h>=hi and c<o
    if long==short:return None
    return (1 if long else -1,l,h)

class BollingerLeg(SessionLeg):
    def __init__(self,mode,cfg,leg):
        super().__init__(mode,cfg,leg);self.experiment['rr']=leg.rr
    def close_bar(self,bar,allow_entry=True,frame=None):
        # Preserve original Profit Depth exit/trailing path; never use its pattern entries here.
        super().close_bar(bar,False,frame);self.watch=None;self.signal_event=None
        if not (allow_entry and self.enabled and not self.position and not self.pending and not self.risk_halt and frame is not None and frame.closed):return
        sigma=getattr(self,'sigma',2.)
        key=('v323_bb20_2',sigma)
        if key not in frame.cache:frame.cache[key]=bollinger_reversal(frame.bars,sigma)
        signal=frame.cache[key]
        if not signal:return
        side,lo,hi=signal
        if not self.allows_side(side):return
        end=frame.closed[0]+self.timeframe*60000
        stop=min(lo,bar[2])*(1-self.cfg.buffer_pct/100) if side==1 else max(hi,bar[1])*(1+self.cfg.buffer_pct/100)
        self.watch=dict(side=side,stop=stop,pattern=f'BB20_{sigma:g}',entry_style='close',signal_id=f'{self.mode}:{end}')
        self.signal_event=dict(event='signal',reason='watch_created',pattern=f'BB20_{sigma:g}',side='long' if side==1 else 'short',entry_style='close',timeframe=self.timeframe,signal_id=self.watch['signal_id'],candidate=dict(self.watch))


def sma_flags(bars,params=(20,50,200,5)):
    """Early V3.1 long and symmetric short, using only completed bars."""
    fast,slow,n,lag=params
    if len(bars)<n+lag:return None,None
    c=[b[3] for b in bars]
    ma=lambda n,lag=0:sum(c[len(c)-n-lag:len(c)-lag])/n
    long=ma(fast)>ma(slow) and c[-1]>ma(n) and ma(n)>ma(n,lag)
    short=ma(fast)<ma(slow) and c[-1]<ma(n) and ma(n)<ma(n,lag)
    return long,short

class SMALeg(SessionLeg):
    """No candle pattern or SMA exit. SL = filled price +/- full signal range.
    Outside USA: arm TP at 2R, exit on 0.25R retracement. USA: fixed 2R.
    Exit decisions use executable best bid/ask; origin leg survives boundaries.
    """
    fixed_entry_distance=True
    def __init__(self,mode,cfg,leg):
        super().__init__(mode,cfg,leg)
        self.experiment['trailing']=False
        self.sma_bars=None;self.flags=(None,None);self.edges=(False,False)
    def refresh(self,frame):
        if self.sma_bars is frame.bars:return
        self.sma_bars=frame.bars
        params=getattr(self,'sma_params',(20,50,200,5))
        key=('v327_sma_flags',params)
        if key not in frame.cache:
            curr=sma_flags(frame.bars,params);prev=sma_flags(frame.bars[:-1],params)
            frame.cache[key]=(curr,tuple(a is False and b is True for a,b in zip(prev,curr)))
        self.flags,self.edges=frame.cache[key]
    def permits_entry(self,side,code=None):return self.flags[0 if side==1 else 1] is True
    def levels(self,fill,q):
        s=q['side'];d=q['stop_distance'];return fill-s*d,fill+s*(self.leg_spec.rr or 2)*d
    def tick(self,ts,price,now,frame=None):
        self.signal_event=None;self.last=price
        if frame is None:return None
        self.refresh(frame);self.bars=frame.bars;self.minute=frame.bucket;self.bar=frame.bar
        if not (frame.closed and self.enabled and not self.position and not self.pending and not self.risk_halt and self.session_allows(now) and self.session_allows(ts)):return frame.closed
        long,short=self.edges
        if long==short:return frame.closed
        side=1 if long else -1
        if not self.allows_side(side):return frame.closed
        bar=frame.bars[-1];dist=float(bar[1]-bar[2])*getattr(self,"stop_scale",1.)
        if not math.isfinite(dist) or not 0<dist<price/2:return frame.closed
        name='SMA V3.1 Long' if side==1 else 'SMA V3.1 Short';sid=f'{self.mode}:{frame.closed[0]}'
        self.pending=dict(kind='entry',side=side,stop=price-side*dist,stop_distance=dist,pattern=name,signal_id=sid,signal_price=price,signal_ms=now,due=now+self.cfg.latency_ms,entry_style='trend')
        self.signal_event=dict(event='signal',reason='candidate',pattern=name,side='long' if side==1 else 'short',entry_style='trend',timeframe=self.timeframe,signal_id=sid,candidate=dict(self.pending))
        return frame.closed
    def quote_depth(self,*args,**kwargs):
        q=self.pending
        event=super().quote_depth(*args,**kwargs)
        if event and event.get('event')=='entry':
            self.position.update(stop_distance=q['stop_distance'],initial_stop=self.position['stop'],trailing_tp=self.leg_spec.session=='outside',trail_peak=None)
        return event

def make_leg(mode,cfg,leg):
    cls={'pattern':SessionLeg,'ema_pattern':EMAPatternLeg,'bollinger':BollingerLeg,'sma_v31':SMALeg}.get(leg.signal,EMALeg)
    return cls(mode,cfg,leg)


def managed(mode):return study.TESTS.get(mode,{}).get('capital')=='rolling7' or mode in FILTERS or mode in USA_COMBOS or mode in SMA_COMBOS

class SessionPaper(DepthPaper):
    def __init__(self,mode,cfg):
        # The original Profit Depth RR and account-level bot stop are fixed for these candidates.
        super().__init__('profit_depth_3m',replace(cfg,rr=7.,max_drawdown_pct=10.))
        if mode in ALWAYS_328:
            self.cfg=replace(self.cfg,risk_pct=2.,buffer_pct=.1)
            self.original_mode=self.parent_mode='always_depth'
        selected=study.TESTS.get(mode,{})
        if selected.get('main50b_selected'):
            opt=selected['legs'][0]
            self.cfg=replace(self.cfg,risk_pct=opt['risk'],buffer_pct=opt['buffer'],rr=opt['leg']['rr'])
            self.original_mode=self.parent_mode='always_depth'
        self.mode=mode;self.spec=SPECS[mode];self.specs=self.spec.legs
        self.timeframe=self.specs[0].tf
        if len(self.specs)==1:self.allowed_side=self.specs[0].side
        self.legs=[make_leg(mode,self.cfg,x) for x in self.specs]
        self.test=study.TESTS.get(mode)
        if self.test:
            for leg,opt in zip(self.legs,self.test['legs']):
                leg.cfg=replace(leg.cfg,buffer_pct=opt.get('buffer',.1),risk_pct=opt.get('risk',cfg.risk_pct))
                leg.macd_periods=tuple(opt.get('macd',(12,26,9)))
                leg.sigma=opt.get('bb',[20,2])[1]
                leg.sma_params=tuple(opt.get('sma',(20,50,200,5)))
                leg.stop_scale=opt.get('stop_scale',1.)
                leg.opt_target=opt.get('target_pct',.2)/100
                leg.cost_multiple=opt.get('cost_multiple',0)
                if self.test.get('pd_pair'):
                    style=opt['style']
                    if style not in ('breakout','close'):raise ValueError(style)
                    leg.pattern_filter={code:style for code in ALL}
                leg.original_first_codes=tuple(opt.get('extra',()))
                if self.test.get('main50b_selected'):
                    assert leg.base_mode=='always_depth' and leg.original_first_codes==EXTRA_50B
                    assert leg.cfg.rr==leg.leg_spec.rr
                if not isinstance(leg,SMALeg):leg.experiment['trailing']=opt.get('trailing',True)
                if 'mult' in opt:
                    leg.experiment.update(atr14_mult=opt['mult'],atr_period=opt['atr'])
        self.watch_leg=None
        use_plan=managed(mode) or study.ACTIVE and 1<=self.spec.rank<=33
        self.capital_plan=CapitalPlan.fresh('rolling7' if study.ACTIVE else 'weekly',cfg.capital) if use_plan else None
        if self.capital_plan:self.balance=self.peak=self.capital_plan.initial_total
        self.session_stats={k:dict(trades=0,wins=0,pnl=0.,gp=0.,gl=0.) for k in ('usa','outside')}
    def active_leg(self):return (self.position or self.pending or {}).get('leg')
    def entry_leg(self,now):
        if self.test:
            i=study.pick(self,now,allowed)
            permitted=self.test.get('leg_allow')
            if i is None or (permitted is not None and i not in permitted):return None
            # 21D only: entry-time classifier matches the leg's timeframe in trade logs.
            # Missing/stale/future classifier fails closed for patterns; BB stays unchanged.
            allowed_regimes=self.test.get('entry_pattern_regimes')
            if allowed_regimes is not None and self.specs[i].signal!='bollinger':
                tf=self.specs[i].tf
                r=getattr(self,'entry_regime_snapshot',{}).get(f'{tf}m_ma',{})
                ts=r.get('asof_ms')
                if ts is None or not 0<=now-ts<=tf*60000+10000 or r.get('regime') not in allowed_regimes:return None
            return i
        if self.mode in SMA_COMBOS:
            cap,weekdays=SMA_COMBOS[self.mode];s=hourly.snapshot(now)
            if weekdays and datetime.fromtimestamp(now/1000,TALLINN).weekday()>=5:return None
            if not s['ready'] or not 1<=s['atr14_pct']<cap:return None
            return 1 if allowed('usa',now) else 0 if allowed('outside',now) else None
        cap=ATR_CAPS.get(self.mode)
        if cap is not None:
            s=hourly.snapshot(now)
            if not s['ready'] or s['atr14_pct']>=cap:return None
        if self.mode in USA_COMBOS:
            if allowed('outside',now):
                if hourly.allows((.9,60,.2),now):return 0
                if self.mode in LOW_VOL_COMBOS:
                    s=hourly.snapshot(now)
                    if s['ready'] and s['chop14'] is not None and .6<=s['atr14_pct']<.9 and s['chop14']<=50 and s['er14']>=.2:return 3
                return None
            if not allowed('usa',now):return None
            s=hourly.snapshot(now)
            if not s['ready'] or s['chop14'] is None:return None
            a,c,e=s['atr14_pct'],s['chop14'],s['er14']
            if a>=.9 and c<=60 and e>=.2:return 1
            if .9<=a<=1.4 and c>=50 and e<.2:return 2
            return None
        if self.mode in FILTERS and not hourly.allows(FILTERS[self.mode],now):return None
        return next((i for i,x in enumerate(self.specs) if allowed(x.session,now)),None)
    @property
    def initial_equity(self):
        p=getattr(self,'capital_plan',None)
        return p.initial_total if p else self.cfg.capital
    def entry_capital(self):
        return self.capital_plan.available(self.balance) if self.capital_plan else self.balance
    def configure_capital(self,mode):
        if not self.spec.rank or mode not in CAPITAL_MODES:raise ValueError('Only MAIN weekly/rolling7')
        if self.enabled or self.position or self.pending:raise ValueError('Stop and close account first')
        if self.capital_plan:self.capital_plan.switch(mode)
        else:
            # Opt-in existing legacy account without inventing a deposit or changing return baseline.
            self.capital_plan=CapitalPlan(mode,max(0.,self.balance/1.1),self.cfg.capital,self.balance)
        self.stats_dirty=True
    def reset_capital_from(self,previous):
        if previous.capital_plan:
            self.capital_plan=CapitalPlan.fresh(previous.capital_plan.mode,self.cfg.capital)
            self.balance=self.peak=self.capital_plan.initial_total
    def advance_capital(self,now):
        if self.capital_plan and (self.enabled or self.run_started_ms is not None or self.capital_plan.day is not None):
            changed=self.capital_plan.advance(now,self.balance,self.enabled and self.risk_halt is None and not self.position and not self.pending)
            self.stats_dirty |= changed
            return changed
        return False
    def mark(self,bid,ask,now=None):
        # Risk halt wins over any allocation increase. No cash is added to the ledger.
        super().mark(bid,ask,now)
        if now is not None:
            self.advance_capital(now)
            if (self.mode in SMA_COMBOS or self.test and self.test.get('regime',{}).get('kind')=='sma') and self.position and not self.pending:
                p=self.position;side=p['side'];price=bid if side==1 else ask
                if price is None or not math.isfinite(price) or price<=0:return
                if side*(price-p['stop'])<=0:self.promote_exit('stop',now,price)
                elif not p.get('trailing_tp'):
                    if side*(price-p['target'])>=0:self.promote_exit('target',now,price)
                else:
                    peak=p.get('trail_peak')
                    if peak is None:
                        if side*(price-p['target'])>=0:p['trail_peak']=price;self.stats_dirty=True
                    elif side*(price-peak)>0:p['trail_peak']=price;self.stats_dirty=True
                    elif side*(peak-price)>=.25*p['stop_distance']:self.promote_exit('trailing_tp',now,price)
    def session_allows(self,now):return self.entry_leg(now) is not None
    def clear_outside_session(self,now):
        i=self.entry_leg(now)
        if self.watch_leg!=i:self.watch=None;self.watch_leg=None
        if self.pending and self.pending['kind']=='entry' and self.pending.get('leg')!=i:self.pending=None
        return i is not None
    def stop(self):
        super().stop();self.watch_leg=None
    def gap(self):
        super().gap();self.watch_leg=None
        for x in self.legs:
            x.hist=None;x._hist_bars=None;x.watch=None
            if isinstance(x,EMAPatternLeg):x.ema_bars=None;x.ema_side=0
            if isinstance(x,SMALeg):x.sma_bars=None;x.flags=(None,None);x.edges=(False,False)
    def invalidate_signals(self):
        self.watch=None;self.watch_leg=None
        if self.pending and self.pending['kind']=='entry':self.pending=None
        for x in self.legs:
            x.hist=None;x._hist_bars=None;x.watch=None
            if isinstance(x,EMAPatternLeg):x.ema_bars=None;x.ema_side=0
            if isinstance(x,SMALeg):x.sma_bars=None;x.flags=(None,None);x.edges=(False,False)
    def restore_state(self,d):
        super().restore_state(d)
        cp=d.get('capital_plan')
        self.capital_plan=CapitalPlan.restore(cp,self.balance) if cp is not None else None
        if managed(self.mode) and self.capital_plan is None:raise ValueError('Missing managed MAIN capital state')
        self.session_stats=d.get('session_stats',self.session_stats)
        if self.position and (type(self.position.get('leg')) is not int or not 0<=self.position['leg']<len(self.legs)):
            raise ValueError('Missing/invalid originating leg in restored MAIN position')
        if self.position and self.pending:self.pending['leg']=self.position['leg']
    def promote_exit(self,reason,now,price):
        super().promote_exit(reason,now,price)
        if self.position and self.pending:self.pending['leg']=self.position['leg']
    def _pull(self,i):
        x=self.legs[i]
        for k in _FIELDS:setattr(x,k,getattr(self,k))
        x.current_regime=self.current_regime
        x._allocated=self.entry_capital();x._account_initial=self.initial_equity
        x.watch=self.watch if self.watch_leg==i else None
        return x
    def _push(self,x,i,event=None):
        for k in _FIELDS:setattr(self,k,getattr(x,k))
        self.watch=x.watch;self.watch_leg=i if self.watch else None
        for obj in (self.position,self.pending):
            if obj is not None:obj['leg']=i
        if event:
            for k in ('trade','execution','rejection'):
                if event.get(k):event[k]['leg']=i
            if event.get('trade'):
                t=event['trade'];session='usa' if entry_allowed(t['entry_ms']) else 'outside';t['entry_session']=session
                p=t['pnl'];s=self.session_stats[session];s['trades']+=1;s['wins']+=int(p>0);s['pnl']+=p;s['gp']+=max(p,0);s['gl']+=max(-p,0)
        return event
    def tick_all(self,ts,price,now,frames):
        self.advance_capital(now)
        self.signal_event=None;self.last=price;self.bars=frames[self.timeframe].bars
        self.clear_outside_session(now)
        # Warm each indicator continuously, including outside its trading session.
        for x in self.legs:x.refresh(frames[x.timeframe])
        i=self.active_leg()
        if i is None:i=self.entry_leg(now)
        if i is None:return frames[self.timeframe].closed
        before_pending=self.pending
        x=self._pull(i);closed=x.tick(ts,price,now,frames[x.timeframe]);self._push(x,i)
        # For opt-in TP-trail only: target touch arms a trail instead of a
        # fixed exit. A stop/risk/manual/previous pending exit is never cancelled.
        retrace=self.test.get('price_trailing_tp_retrace_atr',0.) if self.test else 0.
        if retrace and self.position and before_pending is None:
            p=self.position;side=p['side']
            if self.pending and self.pending.get('kind')=='exit' and self.pending.get('reason')=='target':
                self.pending=None
                if 'tp_trail_peak' not in p:p['tp_trail_peak']=price;p['tp_trail_retrace']=retrace*p['signal_atr14'];self.stats_dirty=True
            if not self.pending and 'tp_trail_peak' in p:
                peak=p['tp_trail_peak']
                if side*(price-peak)>0:p['tp_trail_peak']=price;self.stats_dirty=True
                elif side*(peak-price)>=p['tp_trail_retrace']:
                    self.promote_exit('trailing_tp',now,price)

        # Only the new SL20 trailing paper variant: native trade-price ratchet
        # after ordinary stop/target checks; never loosen or change the fixed TP.
        if self.test and self.test.get('price_trailing_atr') and self.position and not self.pending:
            p=self.position;side=p['side'];d=p['stop_distance']
            new=price-side*d
            if math.isfinite(new) and new>0 and side*(new-p['stop'])>0:
                p['stop']=new;self.stats_dirty=True
        self.signal_event=x.signal_event
        if self.signal_event:self.signal_event['leg']=i
        return closed
    def quote_depth(self,now,bids,asks,qt,nonce):
        self.advance_capital(now)
        self.clear_outside_session(now)
        i=self.active_leg()
        if i is None:return None
        # Recheck both the signal clock and the actual fill quote at an hour boundary.
        if self.pending and self.pending['kind']=='entry' and (managed(self.mode) or self.test) and self.entry_leg(qt)!=i:
            self.pending=None;return None
        x=self._pull(i);result=self._push(x,i,x.quote_depth(now,bids,asks,qt,nonce))
        if self.capital_plan:self.stats_dirty |= self.capital_plan.settle(self.balance)
        return result
    def state(self,bid=None,ask=None):
        d=super().state(bid,ask)
        d.update(display_name=self.spec.name,main_candidate=bool(self.spec.rank),main_rank=self.spec.rank,
                 active_leg=self.active_leg(),component_timeframes=sorted({x.tf for x in self.specs}),session_stats=self.session_stats,
                 leg_specs=[vars(x).copy() for x in self.specs])
        if self.mode in ALWAYS_328:
            d.update(pattern_codes=list(ALL)+(list(EXTRA_50B) if ALWAYS_328[self.mode]=='50b' else []),
                     main_label='MAIN '+ALWAYS_328[self.mode].upper(),rr=7.,risk_pct=2.,buffer_pct=.1,trailing_mode='always')
        if managed(self.mode):
            a,c,e=FILTERS.get(self.mode,(.9,60,.2));d['hourly_filters']=dict(atr14_min_pct=a,chop14_max=c,er14_min=e)
        if self.mode in ATR_CAPS:d['hourly_filters']['atr14_max_exclusive_pct']=ATR_CAPS[self.mode]
        if self.mode in SMA_COMBOS:
            cap,weekdays=SMA_COMBOS[self.mode];d['hourly_filters']=dict(atr14_min_pct=1.,atr14_max_exclusive_pct=cap,chop14_max=None,er14_min=None)
            d['sma_filters']=dict(weekdays_only=weekdays,weekday_timezone='Europe/Tallinn',sma_periods=[20,50,200],slope_lag=5,rr=2.,trailing_tp_retrace_r=.25,stop_basis='signal_high_low',usa_exit='fixed',outside_exit='trailing_tp')
        if self.mode in USA_COMBOS:
            d['usa_filters']=dict(trend=dict(atr14_min_pct=.9,chop14_max=60,er14_min=.2,ema_fast=9,ema_slow=20,rr=2.,side='short'),
                reversal=dict(atr14_min_pct=.9,atr14_max_pct=1.4,chop14_min=50,er14_max_exclusive=.2,period=20,stddev=2.,rr=USA_COMBOS[self.mode],side='both',candle_source='closed live trade OHLC'))
        if self.mode in ATR_CAPS and self.mode in USA_COMBOS:d['usa_filters']['trend']['atr14_max_exclusive_pct']=ATR_CAPS[self.mode]
        if self.mode in LOW_VOL_COMBOS:
            d['low_vol_filters']=dict(atr14_min_pct=.6,atr14_max_exclusive_pct=.9,chop14_max=50,er14_min=.2,rr=LOW_VOL_COMBOS[self.mode],side='long',timeframe=2,session='outside',macd='confirmation',patterns=NO_STAR)
        if self.test:
            g=self.test.get('regime')
            if g:
                d['hourly_filters']=dict(atr14_min_pct=None if g.get('adaptive') or g['tf']!=60 or g['n']!=14 else g['min'],chop14_max=g.get('chop'),er14_min=g.get('er'),atr14_max_exclusive_pct=g.get('cap'))
                d['market_filter']=g
            d['main_label']=self.test['name']
            if self.test.get('main50b_selected'):
                opt=self.test['legs'][0]
                d.update(pattern_codes=list(ALL)+list(EXTRA_50B),selection_number=self.test['number'],
                         source_trial=self.test['source_trial'],rr=opt['leg']['rr'],risk_pct=opt['risk'],
                         buffer_pct=opt['buffer'],trailing_mode='always',min_tp_cost_multiple=opt['cost_multiple'])
        d['capital_plan']=self.capital_plan.state() if self.capital_plan else None
        d['compound_mode']=self.capital_plan.mode if self.capital_plan else 'legacy'
        if self.capital_plan:
            p=self.capital_plan;k=self.entry_capital();d.update(trading_capital=k,allocated_capital=p.allocation,profit_reserve=self.balance-k,total_equity=d['equity'],rolling7_return_pct=p.average,reserve_pct=100*(self.balance-k)/k if k>0 else None)
        return d

def make(mode,cfg):
    if study.TESTS.get(mode,{}).get('trend'):return study.trend_engine(mode,cfg)
    return SessionPaper(mode,cfg)
