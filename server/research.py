"""V1.3.18 research registry and shared UTC-aligned candles."""
from collections import deque
import numpy as np
from strategy import pattern_at, extended_pattern_at, atr5_at, true_range
TIMEFRAMES=(1,3,5,15)
# Selected legacy winners; preserve their original 1m IDs and execution profiles.
RESTORED_MODES=(
    "profit_depth_long_only", "profit_long_only",
    "all_patterns_close_aggressive_depth_long_only_usa_session",
    "all_patterns_close_depth_long_only_usa_session",
)
# mode -> (execution parent, allowed regime, pattern whitelist / entry style)
NEW_MODES={
 'hammer_harami_hybrid_depth':('all_patterns_breakout_depth',None,{1:'breakout',-9:'close'}),
 'all_patterns_close_sideways_depth':('all_patterns_close_depth','sideways',None),
 'all_patterns_breakout_sideways_depth':('all_patterns_breakout_depth','sideways',None),
 'profit_transition':('profit','transition',None),
 'profitable_patterns_close_unknown_depth':('profitable_patterns_close_depth','unknown',None),
 'tr_profit_unknown':('tr_profit','unknown',None),
 'tr_profit_unknown_depth':('tr_profit_depth','unknown',None),
 'trend_adaptive_patterns_breakout_depth':('all_patterns_breakout_depth',None,'adaptive'),
 'trend_adaptive_patterns_close_depth':('all_patterns_close_depth',None,'adaptive'),
 'all_patterns_close_aggressive_bullish_depth':('all_patterns_close_aggressive_depth','bullish',None),
 'profit_transition_long_only':('profit','transition',None),
 'hammer_breakout_depth_long_only':('all_patterns_breakout_depth',None,{1:'breakout'}),
 'bearish_harami_close_depth_short_only':('all_patterns_close_depth',None,{-9:'close'}),
 'profitable_patterns_v2_depth':('all_patterns_breakout_depth',None,{1:'breakout',7:'close',-9:'close',4:'close',-14:'breakout',-5:'breakout'}),
}
# Fixed, additional adverse slippage in percentage points PER fill.
TREND_MODES={
    'trend_extended':('extended',0,0.),
    'trend_early':('early',0,0.),
    'trend_early_slip001':('early',0,.01),
    **{f'trend_{style}{suffix}_{direction}_only':(style,side,slip)
       for style in ('extended','early') for direction,side in (('long',1),('short',-1))
       for suffix,slip in (('',0.),('_slip001',.01),('_slip0025',.025))},
}
ADAPTIVE={'sideways':(1,-14),'bullish':(1,7,-3),'strong_bullish':(11,), 'strong_bearish':(11,), 'transition':(2,1),'unknown':(-9,), 'bearish':()}
def split_tf(mode):
    for tf in TIMEFRAMES[1:]:
        suffix=f'_{tf}m'
        if mode.endswith(suffix): return mode[:-len(suffix)],tf
    return mode,1

def mode_id(mode,tf): return mode if tf==1 else f'{mode}_{tf}m'

def atr14(bars):
    if len(bars)<15:return None
    # Wilder initialization on bounded contiguous history, then recursive smoothing.
    tr=[float(true_range(bars[i][1],bars[i][2],bars[i-1][3])) for i in range(1,len(bars))]
    a=sum(tr[:14])/14
    for x in tr[14:]:a=(13*a+x)/14
    return a

class CandleFrame:
    def __init__(self,tf):
        self.tf=tf;self.width=tf*60000;self.reset()
    def reset(self):
        self.bucket=None;self.bar=None;self.full=False;self.bars=[];self.last_minute=None;self.closed=None;self.cache={}
    def tick(self,ts,price):
        bucket=ts//self.width;minute=ts//60000;self.closed=None;self.cache={};self.gapped=False
        if self.last_minute is not None and minute<self.last_minute:return
        if self.last_minute is not None and minute>self.last_minute+1:self.reset();self.gapped=True
        if self.bucket!=bucket:
            if self.bucket is not None and bucket==self.bucket+1 and self.full and self.last_minute==bucket*self.tf-1:
                self.closed=(self.bucket*self.width,*self.bar)
                self.bars=(self.bars+[self.bar])[-100:]
            elif self.bucket is not None:self.bars=[]
            # First bucket after connection can be partial; never use it.
            self.full=self.bucket is not None and minute==bucket*self.tf
            self.bucket=bucket;self.bar=[price]*4
        else:
            self.bar[1]=max(self.bar[1],price);self.bar[2]=min(self.bar[2],price);self.bar[3]=price
        self.last_minute=minute
    def detector(self,extended):
        if extended not in self.cache:
            a=np.asarray(self.bars,dtype=float)
            self.cache[extended]=(extended_pattern_at if extended else pattern_at)(a,len(a)-1)
        return self.cache[extended]
    def atr(self,n):
        key=('atr',n)
        if key not in self.cache:self.cache[key]=atr14(self.bars) if n==14 else float(atr5_at(np.asarray(self.bars,dtype=float),len(self.bars)-1))
        return self.cache[key]
