import copy, unittest
from paper import Settings
from research import CandleFrame, CANDLE_TIMEFRAMES, TIMEFRAMES, split_tf
from v321 import MAIN_MODES, SPECS, LOW_VOL_COMBOS, USA_COMBOS, NO_STAR, make
from hourly_regime import hourly,HOUR
from test_v321 import OPEN,BEFORE,END,ms,queue,fill
from test_v323 import snapshot,frames

class MultiRegimeTest(unittest.TestCase):
    def tearDown(self):hourly.current=None;hourly.error='test'
    def test_inventory_and_leg_parameters(self):
        self.assertEqual(TIMEFRAMES,(1,3,5,15));self.assertEqual(CANDLE_TIMEFRAMES,(1,2,3,5,15));self.assertEqual(split_tf('profit_depth_2m'),('profit_depth',2))
        for mode,parent,rr in zip(MAIN_MODES[18:22],(17,17,18,18),(.5,.25,.5,.25)):
            p=make(mode,Settings());self.assertEqual(p.specs[:3],SPECS[MAIN_MODES[parent-1]].legs)
            x=p.legs[3];self.assertEqual((x.timeframe,x.base_mode,x.allowed_side,x.experiment['rr']),(2,'profit_depth',1,rr));self.assertEqual(x.leg_spec.patterns,NO_STAR)
            self.assertEqual(p.balance,1100);self.assertEqual(p.entry_capital(),1000);self.assertFalse(p.enabled);self.assertEqual(p.state()['low_vol_filters']['rr'],rr)
    def test_thresholds_sessions_and_stale(self):
        t=ms('2026-12-13','10:00');p=make(MAIN_MODES[18],Settings())
        for a,c,e,w in ((.599,45,.3,None),(.6,50,.2,3),(.8999,50,.2,3),(.9,50,.2,0),(.7,50.01,.3,None),(.7,45,.199,None),(.7,None,.3,None)):
            snapshot(t,a,c,e);self.assertEqual(p.entry_leg(t),w)
        snapshot(t,.655,45.37,.235);self.assertEqual(p.entry_leg(t),3);self.assertIsNone(p.entry_leg(t+HOUR));self.assertIsNone(make(MAIN_MODES[16],Settings()).entry_leg(t))
        snapshot(BEFORE,.7,45,.3);self.assertEqual(p.entry_leg(BEFORE),3);snapshot(OPEN,.7,45,.3);self.assertIsNone(p.entry_leg(OPEN));snapshot(END,.7,45,.3);self.assertEqual(p.entry_leg(END),3)
        snapshot(OPEN,1.,55,.3);self.assertEqual(p.entry_leg(OPEN),1);snapshot(OPEN,1.,55,.1);self.assertEqual(p.entry_leg(OPEN),2)
    def test_macd_and_closed_2m_bars(self):
        f=CandleFrame(2)
        for m in range(75):f.tick(m*60000,100+m*m*.001)
        self.assertEqual(len(f.bars),36);self.assertEqual(f.bars[-1],[100+72**2*.001,100+73**2*.001,100+72**2*.001,100+73**2*.001])
        x=make(MAIN_MODES[18],Settings()).legs[3];x.refresh(f);self.assertTrue(x.permits_entry(1,1));self.assertFalse(x.permits_entry(-1,-1))
        f.tick(77*60000,110);self.assertTrue(f.gapped);self.assertEqual(f.bars,[]);x.refresh(f);self.assertFalse(x.permits_entry(1,1))
    def test_fill_exit_restore_and_pending_cancel(self):
        for mode,rr in LOW_VOL_COMBOS.items():
            p=make(mode,Settings());p.configure_capital('rolling7');snapshot(BEFORE,.7,45,.3);queue(p,3,BEFORE);self.assertEqual(fill(p,BEFORE)['event'],'entry');self.assertEqual(p.position['target'],100+rr);self.assertEqual(p.active_leg(),3)
            q=make(mode,Settings());q.restore_state(copy.deepcopy(p.state()));self.assertEqual(q.active_leg(),3);self.assertEqual(q.capital_plan.mode,'rolling7');snapshot(OPEN,1.,55,.3);self.assertEqual(q.entry_leg(OPEN),1)
            q.tick_all(OPEN,100+rr,OPEN,frames());self.assertEqual(q.pending['kind'],'exit');self.assertEqual(q.pending['leg'],3);self.assertEqual(fill(q,OPEN+300,100+rr)['event'],'exit');self.assertEqual(q.session_stats['outside']['trades'],1)
            snapshot(BEFORE,.7,45,.3);queue(p:=make(mode,Settings()),3,BEFORE);snapshot(OPEN,.7,45,.3);self.assertIsNone(fill(p,OPEN));self.assertIsNone(p.pending)
    def test_risk_halt(self):
        p=make(MAIN_MODES[18],Settings());snapshot(BEFORE,.7,45,.3);queue(p,3,BEFORE);fill(p,BEFORE);p.mark(80.,80.,BEFORE+100);self.assertIsNotNone(p.risk_halt);self.assertEqual(p.pending['leg'],3)
