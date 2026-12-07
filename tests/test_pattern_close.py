import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from depth import DepthPaper
from paper import CLOSE_PATTERN_DEPTH, Settings


class PatternCloseTest(unittest.TestCase):
    def test_close_entry_and_intraminute_market_exit(self):
        for side in (1, -1):
            for reason in ('stop', 'target'):
                with self.subTest(side=side, reason=reason):
                    engine = DepthPaper(CLOSE_PATTERN_DEPTH, Settings())
                    engine.start()
                    for _ in range(5):
                        engine.close_bar([10000, 10004, 9996, 10000])
                    engine.minute = 5
                    engine.skip_first = False
                    engine.bar = ([10000, 10003, 9990, 10002] if side == 1
                                  else [10000, 10010, 9997, 9998])
                    close = engine.bar[3]
                    engine.tick(359999, close, 1000)
                    self.assertIsNone(engine.pending)
                    engine.tick(360001, close-side, 1010)
                    self.assertEqual(engine.pending['side'], side)
                    self.assertEqual(engine.pending['signal_price'], close)
                    self.assertEqual(engine.pending['stop_basis'], 'max_tr_atr5')
                    self.assertIsNone(engine.quote_depth(1310, [(close-.1, 1)], [(close+.1, 1)], 1309, 1))
                    engine.quote_depth(1311, [(close-.1, 1)], [(close+.1, 1)], 1311, 2)
                    trigger = engine.position[reason]
                    engine.tick(360005, trigger, 1400)
                    self.assertEqual(engine.pending['reason'], reason)
                    result = engine.quote_depth(1701, [(trigger-.2, 1)], [(trigger+.2, 1)], 1701, 3)
                    self.assertEqual(result['event'], 'exit')
                    self.assertAlmostEqual(result['trade']['exit'], trigger-side*.2)
                    self.assertIsNone(engine.position)
