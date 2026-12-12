import sys, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
import numpy as np
from strategy import profitable_pattern_allowed, profitable_patterns, extended_patterns, EXTENDED_NAMES, PROFITABLE_PATTERN_CODES
from paper import Settings, PROFITABLE_CLOSE_DEPTH, PROFITABLE_BREAKOUT_DEPTH, ALL_CLOSE_DEPTH, ALL_BREAKOUT_DEPTH, LADDER_MODES
from depth import DepthPaper
from test_all_patterns import BARS

class ProfitablePatternsTest(unittest.TestCase):
    def test_inventory(self):
        wanted={'Bearish Belt Hold','Bullish Belt Hold','Bearish Harami','Evening Star','Bearish Tweezer Top','Hammer'}
        self.assertEqual(len(PROFITABLE_PATTERN_CODES),6)
        self.assertEqual({name for code,name in EXTENDED_NAMES.items() if profitable_pattern_allowed(code)},wanted)
        self.assertFalse(profitable_pattern_allowed(0))
        self.assertEqual(len(LADDER_MODES),18)
    def test_same_entry_for_allowed_pattern(self):
        bars=200-BARS[:,[0,2,1,3]] # Bearish Harami
        for original,filtered in ((ALL_CLOSE_DEPTH,PROFITABLE_CLOSE_DEPTH),(ALL_BREAKOUT_DEPTH,PROFITABLE_BREAKOUT_DEPTH)):
            modes=[DepthPaper(m,Settings()) for m in (original,filtered)]
            for e in modes:
                self.assertFalse(e.enabled)
                e.start()
                for b in bars[:-1]: e.close_bar(b.tolist())
                e.minute=5; e.skip_first=False; e.bar=bars[-1].tolist()
                e.tick(360001,float(bars[-1,3]),1000)
                if original==ALL_BREAKOUT_DEPTH:
                    self.assertIsNone(e.pending)
                    e.tick(360002,float(e.watch['level']),1001)
                self.assertIsNotNone(e.pending)
                self.assertEqual(e.pending['pattern'],'Bearish Harami')
            self.assertEqual(modes[0].pending,modes[1].pending)
            self.assertEqual(modes[0].target_fraction,modes[1].target_fraction)
    def test_filter_backtest_matches_original_allowed(self):
        bars=200-BARS[:,[0,2,1,3]]
        for a,b in zip(profitable_patterns(bars),extended_patterns(bars)):
            np.testing.assert_array_equal(a,b)
    def test_filter_backtest_disallowed(self):
        self.assertEqual(extended_patterns(BARS)[0][-1],1)
        for a in profitable_patterns(BARS):
            self.assertFalse(np.any(a))
    def test_reject_selected_pattern(self):
        for mode in (PROFITABLE_CLOSE_DEPTH,PROFITABLE_BREAKOUT_DEPTH):
            e=DepthPaper(mode,Settings()); e.start()
            for b in BARS[:-1]: e.close_bar(b.tolist())
            with patch('paper.extended_pattern_at',return_value=(5,95.,107.)):
                e.close_bar(BARS[-1].tolist())
            self.assertIsNone(e.watch)
            self.assertIsNone(e.pending)
