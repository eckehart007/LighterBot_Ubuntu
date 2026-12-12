import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
import numpy as np
from strategy import true_range,tr_stop_distance,tr_levels,backtest_tr,patterns,atr5_at
from paper import Paper,Settings
from depth import DepthPaper

class TRTests(unittest.TestCase):
    def test_true_range_gap_and_levels(self):
        self.assertEqual(true_range(110,105,100),10)
        self.assertEqual(true_range(95,90,100),10)
        self.assertEqual(true_range(110,90,100),20)
        self.assertEqual(tr_stop_distance(110,105,100),2)
        for side in (-1,1):
            stop,target=tr_levels(10000,side,10)
            self.assertAlmostEqual(stop,10000-side*10)
            self.assertAlmostEqual(target,10000+side*20)
    def enter(self,mode,side):
        e=(DepthPaper if mode.endswith('_depth') else Paper)(mode,Settings())
        self.assertFalse(e.enabled); e.start()
        e.pending=dict(kind='entry',due=1300,side=side,stop=9900 if side==1 else 10100,
            signal_tr=50.,stop_distance=10.,pattern='Hammer',signal_price=10000,signal_ms=1000)
        return e
    def test_top_and_depth_actual_entry(self):
        for mode in ('tr_profit','tr_profit_depth'):
            for side in (-1,1):
                e=self.enter(mode,side)
                if isinstance(e,DepthPaper):
                    bid=[(9999,.03),(9998.9,1)];ask=[(10000,.03),(10000.1,1)]
                    self.assertIsNone(e.quote_depth(1299,bid,ask,1299,1))
                    result=e.quote_depth(1300,bid,ask,1300,2)
                    self.assertGreater(len(e.position['entry_fills']),1)
                else:
                    self.assertIsNone(e.quote(1299,9999,10000,1,1,1299))
                    result=e.quote(1300,9999,10000,1,1,1300)
                self.assertEqual(result['event'],'entry')
                p=e.position
                self.assertAlmostEqual(p['stop'],p['entry']-side*10)
                self.assertAlmostEqual(p['target'],p['entry']*(1+side*.002))
                self.assertLessEqual(p['qty']*p['entry'],1000+1e-8)
                self.assertLessEqual(p['qty']*10,20+1e-8)
                self.assertIn('mfe_usdc',p)
                self.assertEqual(p['signal_tr'],50)
    def test_signal_tr_only_closed_candles(self):
        e=Paper('tr_profit',Settings());e.start()
        for b in [[100,102,99,101],[101,103,100,102],[102,103,98,103]]:
            e.close_bar(b)
        self.assertIsNotNone(e.watch)
        self.assertAlmostEqual(e.watch['signal_tr'],5)
        self.assertAlmostEqual(e.watch['stop_distance'],1)
        # Later market ticks do not mutate pending distance.
        e.tick(60000,104,1000)
        self.assertAlmostEqual(e.pending['stop_distance'],1)
        e.tick(60001,110,1001)
        self.assertAlmostEqual(e.pending['stop_distance'],1)
    def test_profit_only_trailing(self):
        for mode in ('tr_profit','tr_profit_depth'):
            e=Paper(mode,Settings())
            e.position=dict(side=1,entry=100,stop=95)
            e.close_bar([99,101,97,99]);self.assertEqual(e.position['stop'],95)
            e.close_bar([100,103,99,102]);self.assertEqual(e.position['stop'],99)
            e.close_bar([101,103,98,102]);self.assertEqual(e.position['stop'],99)
    def test_backtest_trigger_next_open_and_stop_first(self):
        # Synthetic independent signal at index 2; 3 is breakout,
        # 4 entry open=100, 4 hits stop and target, 5 exits open=99.
        a=np.array([[100,100,100,100],[100,100,100,100],[100,101,99,100],
          [100,102,99,100],[100,101,99,100],[99,99,99,99]],dtype=float)
        sig=np.array([0,0,1,0,0,0],dtype=np.int8);lo=np.array([0,0,99,0,0,0],dtype=float);hi=np.array([0,0,101,0,0,0],dtype=float)
        r=backtest_tr(a,a,sig,lo,hi,1,0.,0.,0.,1000.,.02,True)
        self.assertEqual(r[3],1); self.assertAlmostEqual(r[0],990.)
        r=backtest_tr(a,a,sig,lo,hi,1,0.,0.,0.,1000.,.02,False)
        self.assertEqual(r[3],1);self.assertAlmostEqual(r[0],1000-1000/101*.4)
    def test_no_signal_no_trades(self):
        a=np.ones((5,4))*100
        sig,lo,hi=patterns(a)
        r=backtest_tr(a,a,sig,lo,hi,1,0.,0.,0.,1000.,.02,True)
        self.assertEqual(r[3],0)
        self.assertEqual(r[0],1000)
    def test_tr_entry_filter_both_sides_and_modes(self):
        for mode in ('tr_profit','tr_profit_depth'):
            for side in (-1,1):
                for adverse,accepted in [(10,True),(10.1,False),(-20,True)]:
                    e=self.enter(mode,side)
                    fill=10000+side*adverse
                    bid=fill if side==-1 else fill-.1
                    ask=fill if side==1 else fill+.1
                    if isinstance(e,DepthPaper):
                        r=e.quote_depth(1300,[(bid,1)],[(ask,1)],1300,1)
                    else:
                        r=e.quote(1300,bid,ask,1,1,1300)
                    self.assertEqual(r['event'],'entry' if accepted else 'entry_skipped')
                    if accepted:
                        self.assertAlmostEqual(e.position['entry_adverse_price'],adverse)
                    else:
                        self.assertIsNone(e.position);self.assertIsNone(e.pending)
                        self.assertEqual(e.rejected,1)
                        self.assertEqual(r['rejection']['reason'],'entry_slippage_limit')
                        self.assertEqual(r['rejection']['max_entry_adverse_price'],10.)
    def test_depth_filters_individual_levels(self):
        # Best price is inside the allowed boundary, next price outside it.
        for side in (-1,1):
            e=self.enter('tr_profit_depth',side)
            e.pending['stop_distance']=.2
            levels=[(10000+side*.1,.06),(10000+side*.3,1)]
            bids=levels if side==-1 else [(9999,1)]
            asks=levels if side==1 else [(10001,1)]
            r=e.quote_depth(1300,bids,asks,1300,1)
            self.assertEqual(r['event'],'entry')
            self.assertAlmostEqual(e.position['qty'],.06)
            self.assertEqual(len(e.position['entry_fills']),1)
            e=self.enter('tr_profit_depth',side)
            e.pending['stop_distance']=.2
            levels=[(10000+side*.1,.03),(10000+side*.3,1)]
            bids=levels if side==-1 else [(9999,1)]
            asks=levels if side==1 else [(10001,1)]
            r=e.quote_depth(1300,bids,asks,1300,1)
            self.assertEqual(r['rejection']['reason'],'insufficient_depth_within_entry_limit')
    def test_backtest_entry_filter_switch(self):
        for side in (-1,1):
            a=np.array([[100,100,100,100],[100,100,100,100],[100,101,99,100],
              [100,102,98,100],[100+side*2,103,97,100],[100,100,100,100]],dtype=float)
            sig=np.array([0,0,side,0,0,0],dtype=np.int8)
            lo=np.array([0,0,99,0,0,0],dtype=float); hi=np.array([0,0,101,0,0,0],dtype=float)
            with_filter=backtest_tr(a,a,sig,lo,hi,1,0.,0.,0.,1000.,.02,True,True)
            without_filter=backtest_tr(a,a,sig,lo,hi,1,0.,0.,0.,1000.,.02,True,False)
            self.assertEqual(with_filter[3],0);self.assertEqual(with_filter[7],1)
            self.assertEqual(without_filter[3],1)

    def test_atr5_stop_uses_mean_even_when_signal_candle_is_wider(self):
        for cls, mode in [(Paper, 'atr5_profit'), (DepthPaper, 'atr5_profit_depth')]:
            e = cls(mode, Settings())
            e.start()
            for bar in [[100, 101, 99, 100]] * 5:
                e.close_bar(bar)
            self.assertIsNone(e.watch)
            e.close_bar([100, 101, 91, 101])
            self.assertAlmostEqual(e.watch['signal_atr5'], 3.6)
            self.assertAlmostEqual(e.watch['stop_distance'], .72)
            self.assertAlmostEqual(e.watch['max_entry_adverse_price'], 2.)
            self.assertEqual(e.watch['stop_basis'], 'atr5')

    def test_hybrid_closed_atr_and_signal_filter(self):
        e=Paper('tr_hybrid_profit',Settings());e.start()
        bars=[[100,110,90,100]]*5+[[100,101,96,101]]
        for b in bars: e.close_bar(b)
        self.assertIsNotNone(e.watch)
        self.assertAlmostEqual(e.watch['signal_tr'],5.)
        self.assertAlmostEqual(e.watch['signal_atr5'],17.)
        self.assertAlmostEqual(e.watch['stop_distance'],3.4)
        self.assertAlmostEqual(e.watch['max_entry_adverse_price'],1.)
        self.assertAlmostEqual(atr5_at(np.asarray(bars,dtype=float),5),17.)
        e.tick(60000,102,1000)
        self.assertIsNotNone(e.pending)
        e.tick(60001,120,1001)
        self.assertAlmostEqual(e.pending['stop_distance'],3.4)
        self.assertAlmostEqual(e.pending['max_entry_adverse_price'],1.)

    def test_hybrid_both_sides_separate_sl_and_entry_limit(self):
        for mode in ('tr_hybrid_profit','tr_hybrid_profit_depth'):
            for side in (-1,1):
                for adverse,accepted in [(10.,True),(10.1,False),(-20.,True)]:
                    e=self.enter(mode,side)
                    e.pending.update(stop_distance=20.,signal_atr5=100.,max_entry_adverse_price=10.)
                    fill=10000+side*adverse
                    bid=fill if side==-1 else fill-.1
                    ask=fill if side==1 else fill+.1
                    if isinstance(e,DepthPaper):
                        r=e.quote_depth(1300,[(bid,1)],[(ask,1)],1300,1)
                    else:
                        r=e.quote(1300,bid,ask,1,1,1300)
                    self.assertEqual(r['event'],'entry' if accepted else 'entry_skipped')
                    if accepted:
                        self.assertAlmostEqual(e.position['initial_stop'],fill-side*20.)
                        self.assertAlmostEqual(e.position['target'],fill*(1+side*.002))
                        self.assertEqual(e.position['signal_atr5'],100.)
                        self.assertEqual(e.position['max_entry_adverse_price'],10.)
                    else:
                        self.assertEqual(r['rejection']['reason'],'entry_slippage_limit')
                        self.assertEqual(r['rejection']['max_entry_adverse_price'],10.)

    def test_hybrid_depth_each_level_obeys_tr_limit(self):
        for side in (-1,1):
            e=self.enter('tr_hybrid_profit_depth',side)
            e.pending.update(stop_distance=1.,signal_atr5=5.,max_entry_adverse_price=.2)
            levels=[(10000+side*.1,.06),(10000+side*.3,1)]
            bids=levels if side==-1 else [(9999,1)]
            asks=levels if side==1 else [(10001,1)]
            r=e.quote_depth(1300,bids,asks,1300,1)
            self.assertEqual(r['event'],'entry')
            self.assertEqual(len(e.position['entry_fills']),1)
            self.assertAlmostEqual(e.position['qty'],.06)
            self.assertAlmostEqual(e.position['stop_distance'],1.)

    def test_hybrid_backtest_distinct_stop_and_filter(self):
        # Last closed TR=2, ATR5=8.4, stop distance=1.68, entry cap=.4.
        a=np.array([[100,105,95,100]]*5+[[100,101,99,100],
            [100,102,100.0,101],[101.5,102,100,101.5],[101.5,101.5,101.5,101.5]],dtype=float)
        sig=np.zeros(len(a),dtype=np.int8); sig[5]=1
        lo=np.zeros(len(a)); hi=np.zeros(len(a)); lo[5]=99; hi[5]=101
        filtered=backtest_tr(a,a,sig,lo,hi,1,0.,0.,0.,1000.,.02,True,True,True)
        unfiltered=backtest_tr(a,a,sig,lo,hi,1,0.,0.,0.,1000.,.02,True,False,True)
        self.assertEqual(filtered[3],0)
        self.assertEqual(unfiltered[3],1)
        fixed=backtest_tr(a,a,sig,lo,hi,1,0.,0.,0.,1000.,.02,False,False,False)
        hybrid=backtest_tr(a,a,sig,lo,hi,1,0.,0.,0.,1000.,.02,False,False,True)
        self.assertLess(fixed[0],1000.)
        self.assertGreater(hybrid[0],1000.)

if __name__=='__main__': unittest.main()
