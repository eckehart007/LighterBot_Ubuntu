"""Paper capital allocation; all balances remain in one ledger, reserve is never sized into an order.
Returns are realized net cash changes divided by the trading allocation at day start.
No external deposits, no synthetic fills, no transfers from reserve on loss days.
"""
from dataclasses import dataclass, field, asdict
from datetime import datetime
from zoneinfo import ZoneInfo
import math

TZ=ZoneInfo('Europe/Tallinn')
MODES=('weekly','rolling7')

def day_of(now):return datetime.fromtimestamp(now/1000,TZ).date().toordinal()

@dataclass
class CapitalPlan:
    mode:str
    allocation:float
    initial_total:float
    last_balance:float
    day:int|None=None
    day_start:float=0.
    day_pnl:float=0.
    history:list=field(default_factory=list)
    week_count:int=0
    week_pnl:float=0.
    last_rebalance_day:int|None=None
    decision:str='waiting_for_first_day'

    @classmethod
    def fresh(cls,mode,trading):
        return cls(mode,trading,trading*1.1,trading*1.1)

    def state(self):return asdict(self)

    @classmethod
    def restore(cls,data,balance):
        p=cls(**data)
        if p.mode not in MODES or not all(math.isfinite(x) for x in (p.allocation,p.initial_total,p.last_balance,p.day_start,p.day_pnl,p.week_pnl)) or p.initial_total<=0 or p.allocation<0 or abs(p.last_balance-balance)>1e-6:
            raise ValueError('Invalid persisted compound state')
        return p

    def switch(self,mode):
        if mode not in MODES:raise ValueError('Unknown compound mode')
        if self.mode!=mode:
            self.mode=mode;self.week_count=0;self.week_pnl=0.;self.decision='mode_changed'

    @property
    def average(self):return sum(x['return_pct'] for x in self.history)/7 if len(self.history)==7 else None

    def available(self,balance):
        return max(0.,min(balance,self.allocation,self.allocation+self.day_pnl))

    def settle(self,balance):
        delta=balance-self.last_balance
        if delta==0:return False
        self.last_balance=balance;self.day_pnl+=delta
        return True

    def advance(self,now,balance,can_rebalance):
        """Called before orders/quotes. Only finished local days, at most one decision per day.
        If not flat at the first observation of a new day, skip that day's increase.
        Unobserved calendar days have zero realized PnL (no paper fills while offline).
        """
        d=day_of(now)
        if self.day is None:
            self.day=d;self.day_start=self.allocation;self.last_balance=balance;return True
        if d<=self.day:return False
        # Normally unchanged: all fills already settle in their own durable snapshot.
        self.settle(balance)
        gap=d-self.day
        for i in range(gap):
            prev=self.day+i;pnl=self.day_pnl if i==0 else 0.
            start=self.day_start if i==0 else self.allocation
            if i==0:self.allocation=self.available(balance)
            ret=100*pnl/start if start>0 else 0.
            self.history=(self.history+[dict(day=prev,pnl=pnl,return_pct=ret)])[-7:]
            self.week_count+=1;self.week_pnl+=pnl
            due=False
            if self.mode=='weekly':
                if self.week_count>=7:
                    due=self.week_pnl>0;self.week_count=0;self.week_pnl=0.
                    self.decision='weekly_positive' if due else 'weekly_nonpositive'
                else:self.decision='weekly_waiting'
            else:
                due=pnl>0 and self.average is not None and self.average>0
                self.decision='rolling_positive' if due else 'rolling_waiting_or_nonpositive'
            # Never retrospectively reallocate across missed dates or while an order is live.
            if due and i==gap-1 and can_rebalance:
                target=max(0.,balance/1.1)
                if target>self.allocation:
                    self.allocation=target;self.last_rebalance_day=d;self.decision='rebalanced'
                else:self.decision='no_available_surplus'
            elif due:self.decision='skipped_not_flat_or_offline'
        self.day=d;self.day_start=self.allocation;self.day_pnl=0.
        return True
