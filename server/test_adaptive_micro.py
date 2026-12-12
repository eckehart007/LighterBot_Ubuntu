import sys, unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
from paper import ALL_CLOSE_MICRO_DEPTH, ALL_CLOSE_DEPTH, Settings
from depth import DepthPaper
from strategy import micro_stop_multiplier, simulated_roundtrip_cost_pct, backtest_tr
from test_all_patterns import BARS

class AdaptiveMicroTest(unittest.TestCase):
    def test_formula(self):
        for n in (0,1,29): self.assertEqual(micro_stop_multiplier(.01,n),.075)
        for c,v in ((0,.05),(.00294,.0794),(.005,.1),(.01,.15),(.02,.2)):
            self.assertAlmostEqual(micro_stop_multiplier(c,30),v)
    def test_window(self):
        e=DepthPaper(ALL_CLOSE_MICRO_DEPTH,Settings())
        for _ in range(29): e.record_micro_cost(.005)
        self.assertEqual(e.micro_sl_mult,.075)
        e.record_micro_cost(.005)
        self.assertAlmostEqual(e.micro_sl_mult,.1)
        for _ in range(30): e.record_micro_cost(.00294)
        self.assertEqual(len(e.micro_cost_samples),30)
        self.assertAlmostEqual(e.micro_sl_mult,.0794)
        self.assertEqual(e.state()['micro_cost_samples'],e.micro_cost_samples)
    def test_cost_excludes_price_movement(self):
        for side in (-1,1):
            ent=100*(1+side*.00002); ext=110*(1-side*.00003); qty=2.
            c=simulated_roundtrip_cost_pct(ent,ext,qty,.01,.02,.00002,.00003,side)
            self.assertAlmostEqual(c,100*(qty*(.002+.0033)+.03)/(ent*qty))
    def test_depth_roundtrip(self):
        for bars in (BARS,200-BARS[:,[0,2,1,3]]):
            e=DepthPaper(ALL_CLOSE_MICRO_DEPTH,Settings(latency_ms=0,fee_pct=.001))
            e.start()
            for b in bars[:-1]: e.close_bar(b.tolist())
            e.minute=5; e.skip_first=False; e.bar=bars[-1].tolist()
            close=float(bars[-1,3])
            e.tick(360001,close,1000)
            r=e.quote_depth(1000,[(close-.001,100)],[(close+.001,100)],1000,1)
            self.assertEqual(r['event'],'entry')
            p=e.position; self.assertEqual(p['sl_multiplier'],.075)
            s=p['side']; target=p['target']; entry=p['entry']; qty=p['qty']
            e.tick(360002,target,1100)
            r=e.quote_depth(1100,[(target-.001,100)],[(target+.001,100)],1100,2)
            self.assertEqual(r['event'],'exit')
            t=r['trade']
            expected=100*(.002*qty+t['entry_fee']+t['exit_fee'])/(entry*qty)
            self.assertAlmostEqual(t['roundtrip_cost_pct'],expected)
            self.assertAlmostEqual(e.micro_cost_samples[0],expected)
    def test_backtest_adaptive_initial(self):
        a=np.array([[100,100.01,99.99,100]]*6+[[100,100.1,99.96,100.08],[100.08,100.09,100.07,100.08]],dtype=float)
        sig=np.zeros(len(a),dtype=np.int64); sig[5]=1
        a[5]=[100,100.5,99.5,100]
        args=(a,a,sig,a[:,2],a[:,1],1,0.,0.,0.,1000.,.02,False,True,True,False,True,.0005)
        r=backtest_tr(*args,True)
        self.assertEqual(r[3],1)
        self.assertAlmostEqual(r[0],1000.5)
