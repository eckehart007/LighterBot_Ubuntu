import sys, unittest, copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
import numpy as np
from paper import Settings, LADDER_BASES, MODES
from depth import DepthPaper
from strategy import backtest_tr

class AggressiveTest(unittest.TestCase):
    def enter(self,mode,side):
        e=DepthPaper(mode,Settings(latency_ms=0));e.start()
        e.pending=dict(kind='entry',due=0,side=side,stop=99 if side==1 else 101,pattern='Hammer',signal_price=100,signal_ms=0,signal_tr=5.,signal_atr5=5.,stop_distance=1.,max_entry_adverse_price=1.)
        self.assertEqual(e.quote_depth(0,[(100,100)],[(100,100)],0,1)['event'],'entry')
        return e
    def test_inventory(self):
        for base in LADDER_BASES:
            for suf,side in (('',0),('_long_only',1),('_short_only',-1)):
                m=base[:-6]+'_aggressive_depth'+suf
                self.assertEqual(m in MODES,side==0);e=DepthPaper(m,Settings());orig=DepthPaper(base+suf,Settings())
                self.assertEqual(e.ladder_profile,3);self.assertEqual(e.base_mode,base);self.assertEqual(e.allowed_side,side)
                for a in ('tr_scalping','tr_hybrid','uses_atr5','adaptive_micro','micro_sl_mult'):
                    self.assertEqual(getattr(e,a),getattr(orig,a))
    def test_live_stages_and_runner(self):
        for side in (-1,1):
            mode='tr_hybrid_profit_aggressive_depth'+('_long_only' if side==1 else '_short_only')
            e=self.enter(mode,side);q=e.position['qty'];initial_stop=e.position['stop']
            def tick(t,frac,fill=True):
                px=100*(1+side*frac);e.tick(t,px,t)
                return e.quote_depth(t,[(px,100)],[(px,100)],t,t+1) if fill else None
            self.assertEqual(e.position['ladder_stage'],1)
            self.assertIsNone(tick(1,.00021));self.assertEqual(e.position['stop'],initial_stop);self.assertIsNone(e.pending)
            self.assertAlmostEqual(e.position['qty'],q)
            for t,frac,left,lock in ((2,.00051,.95,0),(3,.00076,.90,0),(5,.00151,.80,.001),(6,.00201,.60,.0015)):
                if t==5:
                    self.assertIsNone(tick(4,.00101));self.assertAlmostEqual(e.position['stop'],100*(1+side*.0005))
                r=tick(t,frac);self.assertEqual(r['event'],'ladder_exit');self.assertAlmostEqual(e.position['qty'],q*left)
                self.assertAlmostEqual(e.position['stop'],100*(1+side*lock))
            # restart preserves 60% runner and ratcheted stop
            restored=DepthPaper(mode,Settings(latency_ms=0));restored.restore_state(copy.deepcopy(e.state()));e=restored
            self.assertAlmostEqual(e.position['qty'],q*.60)
            tick(7,.005);self.assertAlmostEqual(e.position['stop'],100*(1+side*.0045))
            r=tick(8,.0044);self.assertEqual(r['event'],'exit');self.assertEqual(e.trades,1)
            self.assertAlmostEqual(r['trade']['pnl'],q*100*(.05*.00051+.05*.00076+.10*.00151+.20*.00201+.60*.0044))
            self.assertAlmostEqual(e.balance,1000+r['trade']['pnl'])
    def test_stop_overrides_unfilled_tp_and_lock(self):
        for side in (-1,1):
            e=self.enter('tr_profit_aggressive_depth',side);q=e.position['qty']
            def tick(t,f): e.tick(t,100*(1+side*f),t)
            tick(1,.00051);self.assertEqual(e.pending['reason'],'tp2')
            tick(2,.00101);self.assertAlmostEqual(e.position['stop'],100*(1+side*.0005))
            tick(3,.0004);self.assertEqual(e.pending['reason'],'stop');self.assertNotIn('ladder_stage',e.pending)
            self.assertAlmostEqual(e.position['qty'],q)
    def test_backtest_runner(self):
        for side in (-1,1):
            a=np.array([[100,101,99,100]]*3+[[100,100.001,99.999,100]]+[[100*(1+side*t)]*4 for t in (.00021,.00051,.00076,.00101,.00151,.00201,.005,.0044)],float)
            sig=np.zeros(len(a),np.int8);sig[2]=side;lo=np.full(len(a),100.);hi=lo.copy()
            r=backtest_tr(a,a,sig,lo,hi,1,0.,0.,0.,1000.,.02,False,True,False,False,True,.002,False,3,.1)
            self.assertEqual(r[3],1);self.assertAlmostEqual(r[0],1000+1000*(.05*.00051+.05*.00076+.10*.00151+.20*.00201+.60*.0044),places=7)
    def test_backtest_lock(self):
        for side in (-1,1):
            a=np.array([[100,101,99,100]]*3+[[100,100.001,99.999,100]]+[[100*(1+side*t)]*4 for t in (.00051,.00076,.00101,.0004,.005)],float)
            sig=np.zeros(len(a),np.int8);sig[2]=side;lo=np.full(len(a),100.);hi=lo.copy()
            for delayed,expect in ((False,.05*.00051+.05*.00076+.9*.0004),(True,.05*.00076+.05*.00101+.90*.005)):
                r=backtest_tr(a,a,sig,lo,hi,1,0.,0.,0.,1000.,.02,delayed,True,False,False,True,.002,False,3,.1)
                self.assertEqual(r[3],1);self.assertAlmostEqual(r[0],1000+1000*expect,places=7)
