import json,unittest,copy,math
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from capital_plan import CapitalPlan
from hourly_regime import values,hourly,HOUR
from v321 import make,MAIN_MODES,FILTERS,SPECS
from paper import Settings
from test_v321 import queue,fill,BEFORE,OPEN

TZ=ZoneInfo('Europe/Tallinn')
START=datetime(2026,12,6,tzinfo=TZ)
def tm(d):return int((START+timedelta(days=d)).timestamp()*1000)

def day(p,balance,n,profit,can=True):
    p.advance(tm(n),balance,can)
    balance+=profit;p.settle(balance)
    return balance

class CompoundTest(unittest.TestCase):
    def test_weekly_net_rebalance(self):
        p=CapitalPlan.fresh('weekly',1000);b=1100
        for i,v in enumerate([20,20,-10,0,20,20,30]):b=day(p,b,i,v)
        self.assertAlmostEqual(p.available(b),990)
        p.advance(tm(7),b,True);self.assertAlmostEqual(b,1200)
        self.assertAlmostEqual(p.available(b),1200/1.1);self.assertAlmostEqual(b-p.available(b),p.available(b)*.1)
        self.assertEqual(p.last_rebalance_day,p.day)
    def test_rolling_positive_and_zero_loss(self):
        p=CapitalPlan.fresh('rolling7',1000);b=1100
        for i,v in enumerate([20,20,20,20,20,20,20]):b=day(p,b,i,v)
        self.assertEqual(p.allocation,1000);p.advance(tm(7),b,True)
        self.assertAlmostEqual(p.allocation,b/1.1);a=p.allocation;r=b-a
        b=day(p,b,7,-10);self.assertAlmostEqual(p.available(b),a-10)
        self.assertAlmostEqual(b-p.available(b),r)
        p.advance(tm(8),b,True);self.assertAlmostEqual(p.allocation,a-10)
        p.advance(tm(9),b,True);self.assertAlmostEqual(p.allocation,a-10)
        b=day(p,b,9,10);p.advance(tm(10),b,True);self.assertAlmostEqual(p.allocation,b/1.1)
    def test_negative_average_and_offline(self):
        p=CapitalPlan.fresh('rolling7',1000);b=1100
        for i,v in enumerate([-20,-20,0,0,0,0,1]):b=day(p,b,i,v)
        p.advance(tm(7),b,True);self.assertLess(p.average,0);self.assertEqual(p.allocation,960)
        p.advance(tm(15),b,True);self.assertEqual(p.average,0);self.assertEqual(p.allocation,960)
    def test_restart_no_double_and_open_skip(self):
        p=CapitalPlan.fresh('rolling7',1000);b=1100
        for i in range(7):b=day(p,b,i,20)
        p.advance(tm(7),b,False);self.assertEqual(p.allocation,1000)
        q=CapitalPlan.restore(json.loads(json.dumps(p.state())),b)
        self.assertFalse(q.advance(tm(7)+500,b,True));self.assertEqual(q.allocation,1000)
        b=day(q,b,7,10);q.advance(tm(8),b,True);a=q.allocation
        q=CapitalPlan.restore(q.state(),b);self.assertFalse(q.advance(tm(8)+500,b,True));self.assertEqual(q.allocation,a)
    def test_intraday_no_profit_sizing_and_fee_loss(self):
        p=CapitalPlan.fresh('weekly',1000);p.advance(tm(0),1100,True)
        p.settle(1099);self.assertEqual(p.available(1099),999)
        p.settle(1120);self.assertEqual(p.available(1120),1000)
        p.settle(1090);self.assertEqual(p.available(1090),990);self.assertEqual(1090-p.available(1090),100)
    def test_legacy_optin_no_deposit_and_reset(self):
        e=make(MAIN_MODES[2],Settings());self.assertEqual(e.balance,1000);self.assertIsNone(e.capital_plan)
        e.configure_capital('rolling7');self.assertEqual(e.balance,1000);self.assertAlmostEqual(e.entry_capital(),1000/1.1)
        restored=make(e.mode,Settings());restored.restore_state(copy.deepcopy(e.state()));self.assertEqual(restored.capital_plan.mode,'rolling7');self.assertEqual(restored.balance,1000)
        f=make(e.mode,Settings());f.reset_capital_from(e);self.assertAlmostEqual(f.balance,1100);self.assertEqual(f.entry_capital(),1000)
        f.start();self.assertRaises(ValueError,f.configure_capital,'weekly')

class FilterTest(unittest.TestCase):
    def tearDown(self):hourly.current=None;hourly.error='test'
    def test_formula_and_no_current_candle(self):
        now=tm(0);c=[dict(t=now-(15-i)*HOUR,o=100+i,h=101+i,l=99+i,c=100+i) for i in range(15)]
        r=values(dict(code=200,r='1h',c=c+[dict(t=now,o=100,h=999,l=1,c=900)]),now)
        self.assertAlmostEqual(r['atr14_pct'],200/114);self.assertAlmostEqual(r['er14'],1)
        self.assertAlmostEqual(r['chop14'],100*math.log10(28/15)/math.log10(14))
        self.assertRaises(ValueError,values,dict(code=200,r='1h',c=c[:-1]),now)
    def test_ranks_and_thresholds(self):
        self.assertEqual(list(FILTERS.values())[:7],[(1.,None,None),(1.,60,None),(1.,None,.2),(1.,None,.3),(1.,60,.2),(1.,60,.3),(.9,60,.2)])
        hourly.current=dict(end_ms=tm(0),atr14_pct=.95,chop14=59.,er14=.21)
        self.assertEqual([make(m,Settings()).entry_leg(tm(0)) for m in list(FILTERS)[:7]],[None]*6+[0])
        self.assertIsNone(make(MAIN_MODES[15],Settings()).entry_leg(tm(0)+HOUR))
    def test_entry_size_and_exit_after_regime_closes(self):
        hourly.current=dict(end_ms=tm(0),atr14_pct=1.,chop14=55.,er14=.25)
        e=make(MAIN_MODES[15],Settings());queue(e,0,tm(0));r=fill(e,tm(0));self.assertEqual(r['event'],'entry')
        self.assertAlmostEqual(e.position['qty']*100,1000);self.assertAlmostEqual(e.balance,1100)
        e.promote_exit('manual',tm(0)+HOUR,101)
        r=fill(e,tm(0)+HOUR+300,101);self.assertEqual(r['event'],'exit');self.assertGreater(e.balance,1100)
        self.assertEqual(e.entry_capital(),1000);self.assertGreater(e.state()['profit_reserve'],100)
        f=make(e.mode,Settings());f.restore_state(copy.deepcopy(e.state()));self.assertEqual(f.capital_plan.state(),e.capital_plan.state())
    def test_pending_entry_canceled_and_risk_halt(self):
        e=make(MAIN_MODES[15],Settings());queue(e,0,tm(0));self.assertIsNone(fill(e,tm(0)));self.assertIsNone(e.pending)
        hourly.current=dict(end_ms=tm(0),atr14_pct=1.,chop14=55.,er14=.25)
        queue(e,0,tm(0));fill(e,tm(0));e.mark(85,85,tm(0)+1000);self.assertIsNotNone(e.risk_halt);self.assertFalse(e.enabled);self.assertEqual(e.pending['kind'],'exit')
        self.assertRaises(ValueError,e.start)

if __name__=='__main__':unittest.main()
