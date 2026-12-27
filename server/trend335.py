"""Opt-in fixed paper controls and diagnostics; originals unchanged."""
from paper import TrendPaper

class StudyTrendPaper(TrendPaper):
    def __init__(self,mode,cfg,test):
        super().__init__(mode,cfg)
        self.cost_floor_pct=float(test['cost_floor_pct'])
        self.block_strong_bearish=bool(test.get('block_strong_bearish',False))
        self.be_trigger_pct=test.get('be_trigger_pct')
        self.be_lock_pct=test.get('be_lock_pct')
    def allows_side(self,side):
        # Only gate NEW entries; native hold_side, onset and exits stay intact.
        return super().allows_side(side) and not (self.block_strong_bearish and self.current_regime=='strong_bearish')
    def mark(self,bid,ask,now=None):
        super().mark(bid,ask,now)
        p=self.position
        if not p or self.be_trigger_pct is None or now is None or not bid or not ask or not 0<bid<=ask or self.pending or self.risk_halt:return
        side=p['side'];price=bid if side==1 else ask
        # Trigger on observed executable side (latency and liquidity still apply).
        if p.get('be_armed_ms') is None and side*(price-p['entry'])/p['entry']>=self.be_trigger_pct/100-1e-12:
            p.update(stop=p['entry']*(1+side*self.be_lock_pct/100),be_armed_ms=now)
            self.stats_dirty=True
        elif p.get('be_armed_ms') is not None and side*(price-p['stop'])<=0:
            self.promote_exit('paper_break_even_stop',now,price)
