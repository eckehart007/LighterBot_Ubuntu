import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from depth import DepthPaper
from paper import Paper, Settings


class DrawdownStopTest(unittest.TestCase):
    def test_exact_boundary_latches_and_cancels_entry(self):
        e = Paper("profit", Settings())
        e.start()
        e.peak = 1100
        e.balance = 991
        e.quote(999, 100, 101, 10, 10, 999)
        self.assertIsNone(e.risk_halt)
        e.balance = 990
        e.pending = {"kind": "entry", "due": 0}
        e.quote(1000, 100, 101, 10, 10, 1000)
        self.assertFalse(e.enabled)
        self.assertIsNone(e.pending)
        self.assertEqual(e.state()["risk_halt"]["floor"], 990)
        with self.assertRaises(ValueError):
            e.start()

    def test_open_depth_position_exits_after_fresh_quote_and_latency(self):
        e = DepthPaper("profit_depth", Settings())
        e.start()
        e.pending = dict(kind="entry", side=1, stop=99, signal_price=100,
                         signal_ms=0, due=300, pattern="Hammer")
        e.quote_depth(300, [(100, 10)], [(100, 10)], 300, 1)
        e.quote_depth(4000, [(90, 10)], [(91, 10)], 300, 2)
        self.assertIsNone(e.risk_halt)
        e.quote_depth(4000, [(90, 10)], [(91, 10)], 4000, 3)
        self.assertEqual(e.pending["reason"], "max_drawdown")
        result = e.quote_depth(4300, [(89, 4)], [(90, 10)], 4300, 4)
        self.assertEqual(result["event"], "partial_exit")
        result = e.quote_depth(4600, [(88, 10)], [(89, 10)], 4600, 5)
        self.assertEqual(result["event"], "exit")
        self.assertIsNone(e.position)
        self.assertFalse(e.enabled)
        self.assertLess(e.balance, 900)
