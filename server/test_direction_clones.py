import sys, unittest, copy
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
from paper import Paper, Settings, MODES, ORIGINAL_MODES, split_direction, EXTENDED_MODES, PROFITABLE_MODES
from depth import DepthPaper

class DirectionsTest(unittest.TestCase):
    def make(self,m): return (DepthPaper if split_direction(m)[0].endswith('_depth') else Paper)(m,Settings())
    def test_inventory_and_profiles(self):
        self.assertEqual(len(ORIGINAL_MODES),34)
        self.assertEqual(len(set(MODES)),268)
        for m in ORIGINAL_MODES:
            orig=self.make(m)
            for suffix,side in (('_long_only',1),('_short_only',-1)):
                c=self.make(m+suffix)
                self.assertEqual(type(orig),type(c))
                for attr in ('base_mode','ladder_profile','target_fraction','tr_scalping','tr_hybrid','uses_atr5','adaptive_micro','stop_basis'):
                    self.assertEqual(getattr(orig,attr),getattr(c,attr),(m,attr))
                self.assertEqual(c.allowed_side,side)
                self.assertEqual(c.balance,1000)
                self.assertFalse(c.enabled)
                self.assertIsNot(c.micro_cost_samples,orig.micro_cost_samples)
    def test_signal_filters_and_same_allowed_entries(self):
        for m in ORIGINAL_MODES:
            for side,code in ((1,1),(-1,-3)):
                orig,long,short=[self.make(n) for n in (m,m+'_long_only',m+'_short_only')]
                allowed,blocked=(long,short) if side==1 else (short,long)
                for e in (orig,long,short):
                    e.start(); e.bars=[[100.,105.,95.,101.] for _ in range(5)]
                    with patch('paper.extended_pattern_at' if e.base_mode in EXTENDED_MODES else 'paper.pattern_at',return_value=(code,95.,105.)):
                        e.close_bar([100.,105.,95.,101.])
                    e.minute=5;e.bar=[100.,105.,95.,101.]
                self.assertIsNotNone(orig.watch,m)
                self.assertEqual(orig.watch,allowed.watch,m)
                self.assertIsNone(blocked.watch,m)
                for e in (orig,allowed,blocked): e.tick(300001,105. if side==1 else 95.,1000)
                self.assertIsNotNone(orig.pending,m)
                self.assertEqual(orig.pending,allowed.pending,m)
                self.assertIsNone(blocked.pending,m)
    def test_fill_guard_and_independent_restore(self):
        for m in ORIGINAL_MODES:
            c=self.make(m+'_long_only');c.start();c.pending={'kind':'entry','side':-1,'due':100}
            if isinstance(c,DepthPaper): c.quote_depth(200,[(100.,100.)],[(101.,100.)],200,1)
            else: c.quote(200,100.,101.,100.,100.,200)
            self.assertIsNone(c.pending);self.assertIsNone(c.position)
            c.balance=1004.; state=copy.deepcopy(c.state());restored=self.make(c.mode);restored.restore_state(state)
            self.assertTrue(restored.enabled);self.assertEqual(restored.balance,1004.);self.assertEqual(restored.allowed_side,1)
            self.assertEqual(self.make(m+'_short_only').balance,1000.)
    def test_halt_stays_stopped(self):
        c=self.make('profit_short_only');d=c.state();d.update(enabled=True,risk_halt={'reason':'drawdown'})
        c.restore_state(d);self.assertFalse(c.enabled)
