import unittest
from ui_metrics import main_metrics, DAY_MS

class UiMetricsTest(unittest.TestCase):
    def test_reserve_denominator(self):
        a=dict(equity=1210,initial_equity=1100,run_started_ms=DAY_MS)
        r=main_metrics(a,3*DAY_MS)
        self.assertAlmostEqual(r['total_return_pct'],10)
        self.assertAlmostEqual(r['avg_daily_return_pct'],5)
        self.assertEqual(r['total_pnl'],110)
        self.assertEqual(r['test_duration_days'],2)
    def test_short_run(self):
        a=dict(equity=1020,initial_equity=1000,run_started_ms=DAY_MS)
        self.assertIsNone(main_metrics(a,2*DAY_MS-1)['avg_daily_return_pct'])
        self.assertAlmostEqual(main_metrics(a,2*DAY_MS)['avg_daily_return_pct'],2)
    def test_negative_and_zero(self):
        for equity,ret in [(990,-1),(1000,0)]:
            a=dict(equity=equity,initial_equity=1000,run_started_ms=DAY_MS)
            self.assertAlmostEqual(main_metrics(a,2*DAY_MS)['avg_daily_return_pct'],ret)
    def test_unstarted_or_invalid(self):
        for a in [{},dict(equity=1000,initial_equity=0,run_started_ms=DAY_MS),dict(equity=1000,initial_equity=1000,run_started_ms=None),dict(equity=float('nan'),initial_equity=1000,run_started_ms=DAY_MS)]:
            self.assertIsNone(main_metrics(a,3*DAY_MS)['avg_daily_return_pct'])
    def test_no_mutation(self):
        a=dict(equity=1100,initial_equity=1100,run_started_ms=DAY_MS); before=a.copy();main_metrics(a,2*DAY_MS);self.assertEqual(a,before)
