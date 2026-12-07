import sys, unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
from paper import ALL_CLOSE_DEPTH, ALL_CLOSE_MICRO_DEPTH, Settings
from depth import DepthPaper
from strategy import tr_levels, backtest_tr
from test_all_patterns import BARS

class MicroTest(unittest.TestCase):
    def test_levels_and_signals(self):
        for bars in (BARS,200-BARS[:,[0,2,1,3]]):
            accounts=[DepthPaper(m,Settings()) for m in (ALL_CLOSE_DEPTH,ALL_CLOSE_MICRO_DEPTH)]
            for e in accounts:
                self.assertFalse(e.enabled)
                e.start()
                for b in bars[:-1]: e.close_bar(b.tolist())
                e.minute=5; e.skip_first=False; e.bar=bars[-1].tolist()
                close=float(bars[-1,3])
                e.tick(360001,close,1000)
                self.assertIsNotNone(e.pending)
                r=e.quote_depth(1300,[(close-.01,20)],[(close+.01,20)],1300,1)
                self.assertEqual(r['event'],'entry')
            a,b=[e.position for e in accounts]
            for k in ('entry','qty','side','max_entry_adverse_price','pattern'):
                self.assertEqual(a[k],b[k],k)
            self.assertAlmostEqual(b['stop_distance'],a['stop_distance']*.075/.20)
            self.assertAlmostEqual(b['sl_multiplier'],.075)
            self.assertAlmostEqual(a['target'],a['entry']*(1+a['side']*.002))
            self.assertAlmostEqual(b['target'],b['entry']*(1+b['side']*.0005))
            accounts[1].tick(360002,b['target'],1400)
            self.assertEqual(accounts[1].pending['reason'],'target')
            accounts[0].tick(360002,b['target'],1400)
            self.assertIsNone(accounts[0].pending)
    def test_backtest_target(self):
        a=np.array([[100,100.01,99.99,100]]*6+[[100,100.1,99.99,100.08],[100.08,100.09,100.07,100.08]],dtype=float)
        sig=np.zeros(len(a),dtype=np.int64); sig[5]=1
        args=(a,a,sig,a[:,2],a[:,1],1,0.,0.,0.,1000.,.02,False,True,True,False,True)
        # use larger signal range to avoid stopping before target
        a[5]=[100,100.5,99.5,100]
        orig=backtest_tr(*args)
        micro=backtest_tr(*args,.0005)
        self.assertAlmostEqual(micro[0],1000.5)
        self.assertAlmostEqual(orig[0],1000.8)
