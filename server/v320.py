"""V1.3.20 additions. Keep existing trade-level Profit Depth rules unchanged."""
from dataclasses import replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from v319 import PatternSpec, FilteredDepth, PATTERNS, NEW_MODES, label as old_label, metadata as old_metadata
from paper import Paper

REMOVED=frozenset(m for m,s in PATTERNS.items() if s.sp)
assert len(REMOVED)==60
SELECTED=(2,-2,-1)
SPECS={}
LABELS={}
SECURE=set()
def add(key,name,codes=(),side=0,secure=False):
    m='v320_'+key+'_3m';SPECS[m]=PatternSpec('profit_depth',3,side=side,patterns=codes)
    LABELS[m]=('Secure_' if secure else '')+'Profit Depth – 3m – '+name
    if secure:SECURE.add(m)
add('profit_depth_without_hammer','Without Hammer',(2,3,-1,-2,-3))
add('profit_depth_short_only','Short Only',side=-1)
add('profit_depth_engulfing_only','Engulfing Only',(2,-2))
add('profit_depth_bearish_engulfing_short','Bearish Engulfing Short',(-2,),-1)
add('profit_depth_selected_three','Long Bullish Engulfing Short Bearish Engulfing Shooting Star',SELECTED)
add('profit_depth_secure_original','Original',secure=True)
add('profit_depth_secure_selected_three','Long Bullish Engulfing Short Bearish Engulfing Shooting Star',SELECTED,secure=True)
ACTIVE_NEW=tuple(m for m in NEW_MODES if m not in REMOVED)+tuple(SPECS)
assert len(ACTIVE_NEW)==211

def label(mode):return LABELS[mode] if mode in LABELS else old_label(mode)
def metadata(mode):
    if mode in SPECS:return 3,'continuous',{0:'both',1:'long',-1:'short'}[SPECS[mode].side]
    return old_metadata(mode)

def next_restart(now):
    tz=ZoneInfo('Europe/Tallinn');d=datetime.fromtimestamp(now/1000,tz)
    t=d.replace(hour=16,minute=35,second=0,microsecond=0)
    if t<=d:t+=timedelta(days=1)
    return int(t.timestamp()*1000)

class PatternDepth320(FilteredDepth):
    def __init__(self,mode,cfg):
        super().__init__(mode,cfg,SPECS[mode])
        if self.spec.patterns:self.pattern_filter={x:'breakout' for x in self.spec.patterns}
    def state(self,bid=None,ask=None):
        return dict(super().state(bid,ask),display_name=label(self.mode))

class SecureDepth320(PatternDepth320):
    def __init__(self,mode,cfg):
        super().__init__(mode,replace(cfg,capital=1000.))
        self.balance=self.peak=1100.;self.cycle_base=1100.;self.cycle_peak=1100.
        self.cycle_floor=None;self.halt_until_ms=None;self.auto_resume=False;self.completed_cycles=0;self._settling=False
    @property
    def initial_equity(self):return 1100.
    def entry_capital(self):return min(1000.,max(0.,self.balance))
    def stop(self):
        # External/manual stop or system fault must cancel scheduled restart.
        self.auto_resume=False
        super().stop()
    def restore_state(self,d):
        super().restore_state(d)
        x=d.get('secure_cycle')
        if not x:raise ValueError('Missing secure cycle state')
        self.cycle_base=x['baseline'];self.cycle_peak=x['peak'];self.cycle_floor=x['floor'];self.halt_until_ms=x['halt_until_ms'];self.auto_resume=x['auto_resume'];self.completed_cycles=x['completed_cycles']
    def mark(self,bid,ask,now=None):
        # Paper.mark keeps the original 10% peak-to-equity drawdown rule.
        super().mark(bid,ask,now)
        if now is None:return
        eq=self.equity(bid,ask)
        permanent='reserve_exhausted' if eq<=1000. else 'max_drawdown' if eq<=self.peak*(1-self.cfg.max_drawdown_pct/100) else None
        if permanent:
            if self.risk_halt and self.risk_halt.get('reason')==permanent:return
            self.risk_halt=dict(reason=permanent,timestamp_ms=now,equity=eq,peak=self.peak,floor=1000. if permanent=='reserve_exhausted' else self.peak*(1-self.cfg.max_drawdown_pct/100))
            self.stop();self.halt_until_ms=None
            if self.position:self.promote_exit(permanent,now,bid if self.position['side']==1 else ask)
            return
        if self.risk_halt:
            if (self.risk_halt.get('reason')=='secure_profit_cycle' and self.auto_resume and self.halt_until_ms is not None and now>=self.halt_until_ms and not self.position and not self.pending and not self._settling):
                self.risk_halt=None;self.halt_until_ms=None;self.auto_resume=False
                self.cycle_base=self.cycle_peak=self.balance;self.cycle_floor=None
                self.enabled=True;self.watch=None;self.stats_dirty=True
            return
        if not self.enabled:return
        if eq>self.cycle_peak:self.cycle_peak=eq;self.stats_dirty=True
        gain=self.cycle_peak-self.cycle_base
        if gain+1e-8>=22:
            steps=int((gain-22+1e-8)//2)
            floor=self.cycle_base+20+2*steps
            if self.cycle_floor is None or floor>self.cycle_floor:self.cycle_floor=floor;self.stats_dirty=True
        if self.cycle_floor is not None and eq<=self.cycle_floor:
            self.risk_halt=dict(reason='secure_profit_cycle',timestamp_ms=now,equity=eq,peak=self.cycle_peak,floor=self.cycle_floor)
            self.halt_until_ms=next_restart(now);self.auto_resume=True
            Paper.stop(self)
            if self.position:self.promote_exit('secure_profit_cycle',now,bid if self.position['side']==1 else ask)
            else:self.completed_cycles+=1
    def quote_depth(self,*args,**kwargs):
        self._settling=True
        try:event=super().quote_depth(*args,**kwargs)
        finally:self._settling=False
        if event and event.get('event')=='exit' and self.risk_halt and self.risk_halt.get('reason')=='secure_profit_cycle':self.completed_cycles+=1
        return event
    def state(self,bid=None,ask=None):
        d=super().state(bid,ask);eq=d['equity']
        d.update(trading_capital=1000.,profit_reserve=self.balance-1000.,total_equity=eq,total_return_pct=100*(eq/1100.-1),current_cycle_return_pct=(eq-self.cycle_base)/10.,completed_profit_cycles=self.completed_cycles,secure_profit_floor=self.cycle_floor,halt_until_ms=self.halt_until_ms,secure_profit='Cycle 2.2% / lock 2.0% / step 0.2%',secure_cycle=dict(baseline=self.cycle_base,peak=self.cycle_peak,floor=self.cycle_floor,halt_until_ms=self.halt_until_ms,auto_resume=self.auto_resume,completed_cycles=self.completed_cycles))
        return d

def make(mode,cfg):return (SecureDepth320 if mode in SECURE else PatternDepth320)(mode,cfg)
