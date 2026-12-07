import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
import numpy as np
from depth import DepthPaper
from paper import Settings,LADDER_MODES
from strategy import LADDER_TARGETS,LADDER_STOPS,LADDER_WEIGHTS,backtest_tr

class LadderTest(unittest.TestCase):
    def enter(self,mode,side,fee=0):
        e=DepthPaper(mode,Settings(latency_ms=0,fee_pct=fee)); e.start()
        e.pending=dict(kind='entry',due=0,side=side,stop=99 if side==1 else 101,pattern='Hammer',signal_price=100,signal_ms=0,signal_tr=5.,signal_atr5=5.,stop_distance=1.,max_entry_adverse_price=1.)
        self.assertEqual(e.quote_depth(0,[(100,100)],[(100,100)],0,1)['event'],'entry')
        return e
    def test_long_short_and_accounting(self):
        for profile,name in enumerate(('defensive','balanced')):
            for side in (-1,1):
                e=self.enter('tr_hybrid_profit_'+name+'_depth',side,.01); q=e.position['qty']; entryfee=e.position['entry_fee']
                for i,t in enumerate(LADDER_TARGETS):
                    px=100*(1+side*(t+1e-8)); e.tick(i+1,px,i+1)
                    r=e.quote_depth(i+1,[(px,100)],[(px,100)],i+1,i+2)
                    self.assertEqual(r['event'],'ladder_exit'); self.assertAlmostEqual(e.position['qty'],q*(1-sum(LADDER_WEIGHTS[profile,:i+1])))
                    self.assertAlmostEqual(e.position['stop'],100*(1+side*LADDER_STOPS[i])); self.assertEqual(e.trades,0)
                e.tick(8,100*(1+side*.005),8); self.assertAlmostEqual(e.position['stop'],100*(1+side*.0045))
                px=100*(1+side*.0044); e.tick(9,px,9); r=e.quote_depth(9,[(px,100)],[(px,100)],9,10)
                self.assertEqual(r['event'],'exit'); self.assertAlmostEqual(r['trade']['qty'],q); self.assertEqual(e.trades,1); self.assertAlmostEqual(e.balance,1000+r['trade']['pnl']); self.assertAlmostEqual(r['trade']['pnl'],r['trade']['exit_gross']-r['trade']['exit_fees']-entryfee)
    def test_partial_liquidity_and_stop_override(self):
        e=self.enter('tr_profit_defensive_depth',1); q=e.position['qty']; e.tick(1,100.021,1)
        r=e.quote_depth(1,[(100.021,q*.1)],[(100.021,100)],1,2)
        self.assertEqual(r['event'],'partial_exit'); self.assertAlmostEqual(e.position['qty'],q*.9)
        e.tick(2,98,2); self.assertEqual(e.pending['reason'],'stop'); self.assertNotIn('ladder_stage',e.pending)
        r=e.quote_depth(2,[(98,100)],[(98,100)],2,3); self.assertEqual(r['event'],'exit'); self.assertAlmostEqual(r['trade']['qty'],q)
    def test_modes(self):
        self.assertEqual(len(LADDER_MODES),12)
        self.assertTrue(DepthPaper('all_patterns_close_micro_balanced_depth',Settings()).adaptive_micro)
    def test_backtest_ladder(self):
        for side in (-1,1):
            a=np.array([[100,101,99,100]]*3+[[100,100.001,99.999,100]]+[[100*(1+side*t)]*4 for t in (.00021,.00051,.00076,.00151,.00201,.005,.0044)],float)
            sig=np.zeros(len(a),np.int8); sig[2]=side; lo=np.full(len(a),100.); hi=lo.copy()
            for profile in (1,2):
                r=backtest_tr(a,a,sig,lo,hi,1,0.,0.,0.,1000.,.02,False,True,False,False,True,.002,False,profile,.1)
                expected=1000*(sum(LADDER_WEIGHTS[profile-1]*(LADDER_TARGETS+.00001))+(1-sum(LADDER_WEIGHTS[profile-1]))*.0044)
                self.assertEqual(r[3],1); self.assertAlmostEqual(r[0],1000+expected,places=7)
if __name__=='__main__': unittest.main()
