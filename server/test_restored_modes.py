import sys, unittest, copy
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
from paper import Paper, Settings, MODES, split_direction
from depth import DepthPaper
from research import RESTORED_MODES, TIMEFRAMES, mode_id, CandleFrame
from session import group_matches, session_of

def ms(t): return int(datetime.fromisoformat('2026-12-09T'+t).replace(tzinfo=ZoneInfo('America/New_York')).timestamp()*1000)

class RestoredTest(unittest.TestCase):
    def make(self,m): return (DepthPaper if split_direction(m)[0].endswith('_depth') else Paper)(m,Settings())
    def test_inventory_and_profiles(self):
        self.assertEqual(len(set(MODES)),268)
        self.assertEqual(sum(group_matches(m,'restored') for m in MODES),16)
        for tf in TIMEFRAMES:
            for m in RESTORED_MODES:
                x=self.make(mode_id(m,tf));old=self.make(m)
                self.assertIn(x.mode,MODES);self.assertEqual(x.timeframe,tf)
                for attr in ('allowed_side','usa_only','base_mode','ladder_profile','target_fraction','tr_scalping','tr_hybrid','uses_atr5'):
                    self.assertEqual(getattr(x,attr),getattr(old,attr))
                self.assertEqual(x.allowed_side,1);self.assertFalse(x.allows_side(-1))
                self.assertTrue(group_matches(x.mode,'long'))
                self.assertEqual(session_of(x.mode),'usa' if m.endswith('_usa_session') else 'continuous')
                self.assertFalse(x.enabled)
    def test_usa_session_shared_candle_and_exit(self):
        for tf in TIMEFRAMES:
            for m in RESTORED_MODES[2:]:
                e=self.make(mode_id(m,tf));e.start()
                f=CandleFrame(tf);f.bars=[[100.,103.,97.,100.]]*6;f.bar=[100.]*4;f.bucket=1
                for time,allowed in [('09:39',False),('09:40',True),('16:00',False)]:
                    t=ms(time);f.closed=(t-tf*60000,100.,103.,97.,100.);f.cache={}
                    e.pending=None;e.watch=None
                    with patch('research.extended_pattern_at',return_value=(1,97.,103.)):
                        e.tick(t,100.,t,frame=f)
                    self.assertEqual(e.pending is not None,allowed,(tf,m,time))
                # Outside-session entry fill must be canceled, not executed.
                t=ms('16:00');e.pending=dict(kind='entry',due=t,side=1)
                e.quote_depth(t,[(100.,100.)],[(101.,100.)],t,1)
                self.assertIsNone(e.pending);self.assertIsNone(e.position)
                # Existing positions remain manageable outside session.
                self.assertTrue(e.usa_only);self.assertFalse(e.session_allows(t))
    def test_restored_state(self):
        for m in RESTORED_MODES:
            e=self.make(m);e.balance=1004.;e.trades=5;e.start()
            r=self.make(m);r.restore_state(copy.deepcopy(e.state()))
            self.assertEqual(r.balance,1004.);self.assertEqual(r.trades,5);self.assertTrue(r.enabled)
