"""V1.3.19 registry and additional paper engines. No live order submission."""
from dataclasses import dataclass, replace
from datetime import datetime
from zoneinfo import ZoneInfo
from paper import Paper, TrendPaper, MODES as LEGACY_MODES, split_direction
from depth import DepthPaper
from research import TIMEFRAMES, TREND_MODES, mode_id, split_tf
from session import entry_allowed

SLIPS=(0.,.01,.025)
LONGS=('ribbon_v4_1','early_v3_0','early_v3_1','early_v3_4')
LONG_LABELS=dict(zip(LONGS,('Ribbon V4.1','Early V3.0','Early V3.1','Early V3.4')))
SP_LABELS=('Original','Secure Profit 0.25%','Secure Profit 0.50%','Secure Profit 0.75%','Secure Profit 1.00%', 'Secure Profit 0.50% – Activate at 0.50%', 'Secure Profit 0.50% – Activate at 1.00%', 'Secure Profit Dynamic Moderate','Secure Profit Dynamic Balanced','Secure Profit Dynamic Aggressive','Secure Profit Dynamic Very Aggressive')
SP_D={7:(.5,.4,.3,.3,.25),8:(.5,.3,.25,.25,.2),9:(.5,.25,.2,.15,.1),10:(.5,.15,.1,.1,.05)}

def secure_floor(capital,peak,sp):
    p=100*(peak/capital-1)
    if sp==0:return None
    if sp in (5,6) and p+1e-10 < (.5 if sp==5 else 1.):return None
    if sp>=7:
        idx=sum(p+1e-10>=x for x in (2,3,4,5)); dist=SP_D[sp][idx]
    else:dist={1:.25,2:.5,3:.75,4:1.,5:.5,6:.5}[sp]
    return peak-capital*dist/100

def japan_allowed(ms):
    d=datetime.fromtimestamp(ms/1000,ZoneInfo('Asia/Tokyo'))
    return d.weekday()<5 and 540<=d.hour*60+d.minute<930

def gate(session,ms):
    return entry_allowed(ms) if session=='usa' else japan_allowed(ms) if session=='japan' else True

def slip_id(s):return {0.:'slip0',.01:'slip001',.025:'slip0025'}[s]

def slip_label(s):return f'Slippage {s:g}%'

def readable(m):
    b,tf=split_tf(m)
    if b in TREND_MODES:
        style,side,slip=TREND_MODES[b];return f'{style.title()} { {0:"Both",1:"Long",-1:"Short"}[side]} – {tf}m – {slip_label(slip)}'
    return b.replace('_usa_session',' USA').replace('_long_only',' Long').replace('_short_only',' Short').replace('_',' ').title()+f' – {tf}m'

@dataclass(frozen=True)
class PatternSpec:
    source:str
    tf:int
    session:str='continuous'
    side:int=0
    regimes:tuple=()
    patterns:tuple=()
    sp:int=0

    @property
    def label(self):
        base=readable(self.source).rsplit(' – ',1)[0]
        if self.patterns:base='Selected Candlestick Patterns Close'
        return ' – '.join([base,f'{self.tf}m',*([self.session.upper() if self.session=='usa' else 'Japan'] if self.session!='continuous' else []),*([{1:'Long',-1:'Short'}[self.side]] if self.side else []),*([' & '.join(x.replace('_',' ').title() for x in self.regimes)] if self.regimes else []),*([SP_LABELS[self.sp]] if self.sp else [])])

PATTERNS={}; LONG_MODELS={}; MIXED={}; LABELS={}
def pattern(key,spec):
    m=mode_id('v319_'+key,spec.tf);PATTERNS[m]=spec;LABELS[m]=spec.label;return m
for key,source,tf in [('hybrid','pattern_close_hybrid_depth',1),('always','always_depth',1),('profit_long','profit_depth',1),('all_close','all_patterns_close_depth',3),('profitable_v2','profitable_patterns_v2_depth',3)]:
    pattern('usa_'+key,PatternSpec(source,tf,'usa',1 if key=='profit_long' else 0))
for key,source,tf,side in [('profit','profit_depth',5,0),('always','always_depth',5,0),('all_close_short','all_patterns_close_depth',5,-1),('all_close_short','all_patterns_close_depth',15,-1)]:
    pattern('japan_'+key,PatternSpec(source,tf,'japan',side))
for tf in TIMEFRAMES:
    for r in ('sideways','bullish'):
        pattern('japan_'+r+'_short',PatternSpec('all_patterns_close_depth',tf,'japan',-1,(r,)))
    for session,codes in [('usa',(3,-3,-1,1,-5,6)),('japan',(-1,-2,-4,-14,-3,5))]:
        pattern(session+'_selected_patterns',PatternSpec('all_patterns_close_depth',tf,session,patterns=codes))
pattern('strong_bearish_close_micro_aggressive',PatternSpec('all_patterns_close_micro_aggressive_depth',3,regimes=('strong_bearish',)))
pattern('sideways_pattern_close_hybrid',PatternSpec('pattern_close_hybrid_depth',1,regimes=('sideways',)))
# Transition Profit Depth 15m is included in the following grid, not duplicated.
for tf,regs in [(3,('strong_bullish',)),(3,('unknown',)),(3,('strong_bullish','unknown')),(15,('bullish',)),(15,('transition',)),(15,('bullish','transition'))]:
    for sp in range(11):
        pattern('profit_depth_'+'_'.join(regs)+f'_secure_{sp}',PatternSpec('profit_depth',tf,regimes=regs,sp=sp))
for tf in TIMEFRAMES:
    for long in LONGS:
        for short in (None,'extended','early'):
            for slip in SLIPS:
                m=mode_id(f'v319_{long}'+(f'_with_{short}_short' if short else '_long')+'_'+slip_id(slip),tf)
                LONG_MODELS[m]=(long,short,tf,slip);LABELS[m]=f'{LONG_LABELS[long]} Long'+(f' & {short.title()} Short' if short else '')+f' – {tf}m – {slip_label(slip)}'
P3=PatternSpec('profit_depth',3);P15=PatternSpec('profit_depth',15)
for i,legs in enumerate([(P3,),(P15,),(P3,P15),(replace(P3,session='usa'),),(replace(P3,session='usa',side=-1),),(replace(P3,session='japan',side=-1),),(replace(P15,side=1),),(replace(P3,session='usa'),replace(P15,session='usa')),(replace(P3,session='usa',side=-1),replace(P15,side=1))],1):
    for slip in SLIPS:
        m=f'v319_extended_short_profit_depth_{i}_{slip_id(slip)}';MIXED[m]=(legs,slip);LABELS[m]='Extended Short 1m & '+' & '.join(x.label for x in legs)+' – '+slip_label(slip)
NEW_MODES=tuple((*PATTERNS,*LONG_MODELS,*MIXED))
assert len(NEW_MODES)==len(set(NEW_MODES))==264

def metadata(mode):
    if mode in PATTERNS:
        s=PATTERNS[mode];return s.tf,s.session,{0:'both',1:'long',-1:'short'}[s.side]
    if mode in LONG_MODELS:
        _,short,tf,_=LONG_MODELS[mode];return tf,'continuous','both' if short else 'long'
    if mode in MIXED:return 1,'continuous','both'
    from session import session_of
    return split_tf(mode)[1],session_of(mode),{0:'both',1:'long',-1:'short'}[split_direction(mode)[1]]

def label(mode):return LABELS.get(mode) or readable(mode)

class FilteredDepth(DepthPaper):
    def __init__(self,mode,cfg,spec):
        super().__init__(mode_id(spec.source,spec.tf),cfg)
        self.mode=mode;self.spec=spec;self.allowed_side=spec.side or self.allowed_side
        self.usa_only=spec.session=='usa';self.regime_filter=spec.regimes or self.regime_filter
        if spec.patterns:self.pattern_filter={x:'close' for x in spec.patterns}
    def session_allows(self,now):return gate(self.spec.session,now)
    def tick(self,ts,price,now,frame=None):
        if not self.session_allows(ts):self.watch=None
        return super().tick(ts,price,now,frame)
    def mark(self,bid,ask,now=None):
        super().mark(bid,ask,now)
        floor=secure_floor(self.cfg.capital,self.peak,self.spec.sp)
        if now is not None and floor is not None and self.risk_halt is None and self.equity(bid,ask)<=floor:
            self.risk_halt=dict(reason='secure_profit',timestamp_ms=now,equity=self.equity(bid,ask),peak=self.peak,floor=floor)
            self.stop()
            if self.position:self.promote_exit('secure_profit',now,bid if self.position['side']==1 else ask)
    def state(self,bid=None,ask=None):
        d=super().state(bid,ask);d.update(session=self.spec.session,display_name=label(self.mode),secure_profit=SP_LABELS[self.spec.sp],secure_profit_floor=secure_floor(self.cfg.capital,self.peak,self.spec.sp));return d

def long_flags(model,bars):
    need=255 if model.startswith('ribbon') else 205
    if len(bars)<need:return None,False
    c=[b[3] for b in bars]
    ma=lambda n,lag=0:sum(c[len(c)-n-lag:len(c)-lag])/n
    a,b=ma(20),ma(50);ma200=ma(200)
    if model.startswith('ribbon'):
        ma250=ma(250);entry=a>b and ma200>ma250 and a>ma250 and ma250>ma(250,5);exit=a<=b
    else:
        entry=a>b and c[-1]>ma200 and ma200>ma(200,5)
        exit=not entry if model=='early_v3_0' else a<=b
        if model=='early_v3_4':exit=a<=b and ma(20,1)<=ma(50,1)
    return entry,exit

class LongTrendPaper(TrendPaper):
    def __init__(self,mode,cfg):
        model,short,tf,slip=LONG_MODELS[mode];super().__init__(mode_id('trend_extended',tf),cfg)
        self.mode=mode;self.model=model;self.short=short;self.variant_slip_pct=slip;self.allowed_side=0 if short else 1
        self.trend_style=model;self.long_now=None;self.long_exit=False;self.previous_long=None;self.previous_short=None
    def short_signal(self):return self.short is not None and (self.current_regime=='strong_bearish' or self.short=='early' and self.current_regime=='bearish')
    def signal_side(self,regime):
        # For fill revalidation, conflicting candidates are not filled.
        l=bool(self.long_now);s=self.short_signal()
        if self.pending and self.pending.get("kind")=="entry":
            side=self.pending["side"];return side if (l if side==1 else s) else 0
        return 0 if l==s else 1 if l else -1
    def _manage(self,now,price):
        if self.position:
            if self.position['side']==1 and (self.long_now is None or self.long_exit) or self.position['side']==-1 and self.hold_side(self.current_regime)!=-1:
                self.promote_exit('trend_end',now,price)
    def restore_state(self,d):
        super().restore_state(d);self.previous_long=None;self.previous_short=None
    def gap(self):
        super().gap();self.long_now=None;self.previous_long=None;self.previous_short=None
    def tick(self,ts,price,now,frame=None):
        self.signal_event=None;self.last=price
        if frame is None:return None
        self.bars=frame.bars;self.minute=frame.bucket;self.bar=frame.bar
        if frame.closed or self.long_now is None:
            key=("v319_long",self.model)
            if key not in frame.cache:frame.cache[key]=long_flags(self.model,self.bars)
            self.long_now,self.long_exit=frame.cache[key]
        self._manage(now,price)
        l=self.long_now;s=self.short_signal();ln=l is True and self.previous_long is False;sn=s and self.previous_short is False
        self.previous_long=l;self.previous_short=s
        if self.enabled and not self.position and not self.pending and not self.risk_halt and ln!=sn:
            side=1 if ln else -1
            if (l if side==1 else s):
                q=self._candidate(side,now,price);q['pattern']=LONG_LABELS[self.model]+' Long' if side==1 else self.short.title()+' Short';self.pending=q
                self.signal_event=dict(event='signal',reason='candidate',pattern=q['pattern'],side=side,regime=self.current_regime,entry_style='trend',timeframe=self.timeframe,signal_id=q['signal_id'],candidate=dict(q))
        return frame.closed
    def state(self,bid=None,ask=None):return dict(super().state(bid,ask),display_name=label(self.mode),long_model=self.model,short_model=self.short)

# Only account fields are transferred. Child engines are signal/execution adapters, not accounts.
_FIELDS=('balance','peak','dd','position','pending','enabled','risk_halt','trades','wins','gp','gl','rejected','run_started_ms','last','equity_stats','stats_dirty')
class MixedPaper(DepthPaper):
    def __init__(self,mode,cfg,preempt=True):
        super().__init__(mode,cfg);specs,slip=MIXED[mode];self.specs=specs;self.variant_slip_pct=slip;self.cfg=replace(cfg,extra_slip_pct=cfg.extra_slip_pct+slip)
        self.short_leg=TrendPaper('trend_extended_short_only',self.cfg);self.short_leg.mode=mode
        self.legs=[FilteredDepth(mode,self.cfg,x) for x in specs];self.preempt=preempt;self.prev_short=None;self.wait_short=False;self.regime_short='unknown';self.regime_pattern='unknown';self.leg=None
    def set_regimes(self,snapshot):self.regime_short=snapshot['1m_ma']['regime'];self.regime_pattern=self.regime_short
    def active_leg(self):
        return (self.position or self.pending or {}).get('leg')
    def depth_execution(self):return self.active_leg()!='short'
    def stop(self):
        super().stop();self.wait_short=False
        for x in getattr(self,'legs',[]):x.watch=None
    def gap(self):
        super().gap();self.prev_short=None;self.wait_short=False
        for x in self.legs:x.gap()
    def _pull(self,x):
        for k in _FIELDS:setattr(x,k,getattr(self,k))
        x.current_regime=self.regime_short if x is self.short_leg else self.regime_pattern
    def _push(self,x,leg,event=None):
        for k in _FIELDS:setattr(self,k,getattr(x,k))
        for obj in (self.position,self.pending):
            if obj is not None:obj['leg']=leg
        self.leg=leg if self.position or self.pending else None
        if event and event.get('trade'):event['trade']['leg']=leg
        if event and event.get('rejection'):event['rejection']['leg']=leg
        return event
    def tick_all(self,ts,price,now,frames):
        self.signal_event=None;self.last=price;self.bars=frames[1].bars
        strong=self.regime_short=='strong_bearish';onset=strong and self.prev_short is False;self.prev_short=strong
        if not strong:self.wait_short=False
        active=self.active_leg()
        if onset and self.enabled and not self.risk_halt and active!='short':
            if self.position:
                if self.preempt:self.wait_short=True;self.promote_exit('extended_short_priority',now,price)
            else:
                self.pending=None;self.wait_short=True;active=None
        if active=='short':
            x=self.short_leg;self._pull(x);x._manage(now,price);self._push(x,'short');return frames[1].closed
        if self.wait_short and not self.position and not self.pending and self.enabled and not self.risk_halt:
            x=self.short_leg;self._pull(x);x.pending=x._candidate(-1,now,price);self._push(x,'short');self.wait_short=False
            for child in self.legs:child.watch=None
            return frames[1].closed
        if active is not None:
            x=self.legs[active];self._pull(x);closed=x.tick(ts,price,now,frames[x.timeframe]);self._push(x,active);self.signal_event=x.signal_event
            for i,y in enumerate(self.legs):
                if i!=active:y.watch=None
            return closed
        if not self.enabled or self.risk_halt:return frames[1].closed
        # First eligible candidate wins; 15m before 3m on an exact tie.
        chosen=None;closed=None
        for i in sorted(range(len(self.legs)),key=lambda i:-self.legs[i].timeframe):
            x=self.legs[i];self._pull(x);c=x.tick(ts,price,now,frames[x.timeframe]);
            if x.pending and chosen is None:
                chosen=i;closed=c;self._push(x,i);self.signal_event=x.signal_event;break
        if chosen is not None:
            for i,x in enumerate(self.legs):
                if i!=chosen:x.watch=None
        return closed
    def quote(self,now,bid,ask,bs,az,qt):
        if self.active_leg()!='short':return None
        x=self.short_leg;self._pull(x);return self._push(x,'short',x.quote(now,bid,ask,bs,az,qt))
    def quote_depth(self,now,bids,asks,qt,nonce):
        leg=self.active_leg()
        if leg is None or leg=='short':return None
        x=self.legs[leg];self._pull(x);return self._push(x,leg,x.quote_depth(now,bids,asks,qt,nonce))
    def state(self,bid=None,ask=None):return dict(super().state(bid,ask),display_name=label(self.mode),variant_slippage_pct=self.variant_slip_pct,active_leg=self.active_leg(),combined_priority='Extended Short 1m',priority_policy='preempt' if self.preempt else 'wait',component_timeframes=[1,*[x.tf for x in self.specs]])

def make_new(mode,cfg):
    if mode in PATTERNS:return FilteredDepth(mode,cfg,PATTERNS[mode])
    if mode in LONG_MODELS:return LongTrendPaper(mode,cfg)
    if mode in MIXED:return MixedPaper(mode,cfg)
    raise KeyError(mode)
