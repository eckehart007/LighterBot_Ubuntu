import sys, unittest, json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
from paper import Paper, Settings, LADDER_MODES
from depth import DepthPaper

class RestartTests(unittest.TestCase):
    def restored(self, old, **changes):
        d=json.loads(json.dumps(old.state())); d.update(changes)
        new=type(old)(old.mode, old.cfg); new.restore_state(d); return new
    def test_active_and_stopped(self):
        old=Paper('profit',Settings()); old.start(); old.balance=1012.; old.trades=3
        new=self.restored(old); self.assertTrue(new.enabled); self.assertEqual(new.balance,1012.); self.assertEqual(new.trades,3)
        old.stop(); self.assertFalse(self.restored(old).enabled)
    def test_risk_halt_overrides(self):
        old=Paper('profit',Settings()); old.start()
        new=self.restored(old,risk_halt={'reason':'max_drawdown'}); self.assertFalse(new.enabled); self.assertIsNotNone(new.risk_halt)
        with self.assertRaises(ValueError): new.start()
    def test_legacy_missing_flag(self):
        old=Paper('profit',Settings()); d=old.state(); d.pop('enabled'); old.restore_state(d); self.assertFalse(old.enabled)
    def test_discard_old_entry_and_watch(self):
        old=DepthPaper(LADDER_MODES[0],Settings()); old.start(); old.pending={'kind':'entry','due':50}; old.watch={'side':1}
        new=self.restored(old); self.assertTrue(new.enabled); self.assertIsNone(new.pending); self.assertIsNone(new.watch); self.assertEqual(new.bars,[])
    def test_restore_partial_exit_even_when_disabled(self):
        old=DepthPaper(LADDER_MODES[0],Settings()); old.position={'entry':100.,'qty':2.,'side':1,'entry_fee':0.,'entry_ms':123,'ladder_stage':1,'initial_qty':3.,'stop':100.,'target':100.05,'mfe_usdc':1.}; old.pending={'kind':'exit','due':999,'reason':'tp2','ladder_stage':1,'ladder_remaining':.3}; old.stop()
        new=self.restored(old); self.assertFalse(new.enabled); self.assertEqual(new.position['ladder_stage'],1); self.assertEqual(new.pending['ladder_remaining'],.3); self.assertEqual(new.pending['due'],0); self.assertTrue(new.position['mfe_mae_interrupted'])
    def test_adaptive_costs_preserved(self):
        old=DepthPaper('all_patterns_close_micro_balanced_depth',Settings()); old.start(); old.record_micro_cost(.006)
        new=self.restored(old); self.assertTrue(new.enabled); self.assertEqual(new.micro_cost_samples,[.006])
if __name__=='__main__': unittest.main()
