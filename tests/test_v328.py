import unittest, copy
from v321 import make, ALWAYS_328, EXTRA_50B
from session import group_matches
from research import CandleFrame
from paper import Settings
from test_v321 import OPEN

class AlwaysTest(unittest.TestCase):
    def frame(self,tf,orig,extra):
        f=CandleFrame(tf)
        f.bars=[[99.,100.,99.,100.]]*8
        f.closed=(OPEN-tf*60000,*f.bars[-1])
        f.cache={False:(orig,99.,100.),True:(extra,98.,100.)}
        return f
    def test_inventory(self):
        self.assertEqual(len(ALWAYS_328),7)
        for m,fam in ALWAYS_328.items():
            a=make(m,Settings());d=a.state()
            self.assertFalse(a.enabled)
            self.assertEqual(d['session'],'continuous')
            self.assertTrue(group_matches(m,'main'))
            self.assertTrue(group_matches(m,f'{a.timeframe}m'))
            self.assertEqual(len(d['pattern_codes']),17 if fam=='50b' else 6)
            self.assertEqual(a.legs[0].base_mode,'always_depth')
            self.assertEqual(a.cfg.max_drawdown_pct,10.)
    def test_codes(self):
        for m,fam in ALWAYS_328.items():
            a=make(m,Settings());x=a.legs[0];x.start()
            for c in set(range(-17,22))-{0}:
                f=self.frame(a.timeframe,0,c)
                x.close_bar(f.bars[-1],True,f)
                self.assertEqual(bool(x.watch),fam=='50b' and c in EXTRA_50B)
            for c in (1,2,3,-1,-2,-3):
                f=self.frame(a.timeframe,c,-15)
                x.close_bar(f.bars[-1],True,f)
                self.assertEqual(x.watch['pattern_code'],c)
                self.assertEqual(x.watch['entry_style'],'breakout')
    def test_fill_restart_trailing(self):
        for m in ALWAYS_328:
            a=make(m,Settings());a.start()
            f=self.frame(a.timeframe,1,-15);frames={a.timeframe:f}
            a.tick_all(OPEN,100.,OPEN,frames)
            self.assertEqual(a.pending['pattern_code'],1)
            t=OPEN+a.cfg.latency_ms
            a.quote_depth(t,[(99.99,40.)],[(100.,6.)],t,1)
            p=a.position
            self.assertAlmostEqual(p['fill_fraction'],.6)
            self.assertAlmostEqual(p['stop'],98.901)
            self.assertAlmostEqual(p['target'],100+7*(100-98.901))
            b=make(m,Settings());b.restore_state(copy.deepcopy(a.state()))
            for key in ('entry','qty','side','stop','target','leg','fill_fraction'):self.assertEqual(b.position[key],p[key])
            self.assertTrue(b.position['mfe_mae_interrupted'])
            f.bars=f.bars+[[100.,100.,99.5,99.9]]
            f.closed=(OPEN,*f.bars[-1])
            t=OPEN+60000*a.timeframe
            b.tick_all(t,99.9,t,frames)
            self.assertAlmostEqual(b.position['stop'],99.5)
            f.closed=None;b.tick_all(t+1,99.4,t+1,frames)
            self.assertEqual(b.pending['reason'],'stop')
            t+=301
            b.quote_depth(t,[(99.4,40.)],[(99.5,20.)],t,2)
            self.assertIsNone(b.position);self.assertEqual(b.trades,1)
if __name__=='__main__':unittest.main()
