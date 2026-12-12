import sys
import unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
from strategy import EXTENDED_NAMES, extended_matches, extended_pattern_at, extended_patterns, backtest_tr
from paper import ALL_CLOSE_DEPTH, ALL_BREAKOUT_DEPTH, Settings
from depth import DepthPaper

# A red large candle followed by a small green candle inside its body.
BARS=np.array([[110,111,109,110],[109,110,108,109],[108,109,107,108],
               [107,108,106,107],[106,107,95,96],[98,102,97,101]],dtype=float)

class AllPatternsTest(unittest.TestCase):
    def test_inventory_and_harami(self):
        self.assertEqual(len(EXTENDED_NAMES),38)
        bull,bear=extended_matches(BARS,5)
        self.assertTrue(bull[5])
        self.assertEqual(extended_pattern_at(BARS,5),(5,95.,107.))
        inv=200-BARS[:,[0,2,1,3]]
        bull,bear=extended_matches(inv,5)
        self.assertTrue(bear[9])
        self.assertEqual(extended_pattern_at(inv,5)[0],-9)
        self.assertEqual(extended_pattern_at(BARS,4)[0],0)
    def test_entry_modes(self):
        for mode in (ALL_CLOSE_DEPTH, ALL_BREAKOUT_DEPTH):
            e=DepthPaper(mode,Settings())
            self.assertFalse(e.enabled)
            e.start()
            for bar in BARS[:-1]: e.close_bar(bar.tolist())
            e.minute=5; e.skip_first=False; e.bar=BARS[-1].tolist()
            e.tick(360001,101.,1000)
            if mode==ALL_BREAKOUT_DEPTH:
                self.assertIsNone(e.pending)
                self.assertEqual(e.watch['level'],107.)
                e.tick(360002,107.,1001)
                self.assertEqual(e.pending['signal_price'],107.)
            else:
                self.assertEqual(e.pending['signal_price'],101.)
            self.assertEqual(e.pending['pattern'],'Bullish Harami')
            self.assertEqual(e.pending['stop_basis'],'max_tr_atr5')
            self.assertAlmostEqual(e.pending['max_entry_adverse_price'],1.2)
            self.assertGreaterEqual(e.pending['stop_distance'],1.2)
    def test_backtest_close_does_not_need_breakout(self):
        bars=np.vstack([BARS,[101,101.5,100.9,101.4],[101.4,101.6,101.3,101.5]])
        sig,lo,hi=extended_patterns(bars)
        self.assertEqual(sig[5],1)
        for delayed in (False,True):
            args=(bars,bars,sig,lo,hi,1,0.,0.,0.,1000.,.02,delayed,True,True,False)
            a=backtest_tr(*args,False)
            b=backtest_tr(*args,True)
            self.assertEqual(a[7],0)
            self.assertGreaterEqual(b[7],1)
