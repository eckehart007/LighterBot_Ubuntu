import sys, unittest, copy
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from unittest.mock import patch
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
from session import entry_allowed, backtest_mask, group_matches, USA_SUFFIX
from paper import Paper, Settings, MODES, CONTINUOUS_MODES, split_direction
from depth import DepthPaper
from strategy import backtest, backtest_tr
NY=ZoneInfo('America/New_York')
def ms(s):return int(datetime.fromisoformat(s).replace(tzinfo=NY).timestamp()*1000)
class SessionTest(unittest.TestCase):
    def test_calendar(self):
        for day in ('2026-12-09','2027-03-15','2027-06-07'):
            self.assertFalse(entry_allowed(ms(day+'T09:39:59.999')))
            self.assertTrue(entry_allowed(ms(day+'T09:40')))
            self.assertTrue(entry_allowed(ms(day+'T15:59:59.999')))
            self.assertFalse(entry_allowed(ms(day+'T16:00')))
        for day in ('2026-12-25','2026-12-12','2027-03-26','2025-01-09','2029-01-02'):
            self.assertFalse(entry_allowed(ms(day+'T10:00')))
        self.assertTrue(entry_allowed(ms('2026-12-24T12:59')))
        self.assertFalse(entry_allowed(ms('2026-12-24T13:00')))
    def test_inventory(self):
        self.assertEqual(len(MODES),268)
        self.assertEqual(len(set(MODES)),268)
        for m in CONTINUOUS_MODES:
            c=m+USA_SUFFIX
            self.assertNotIn(c,MODES);self.assertEqual(split_direction(c),split_direction(m))
            a,b=Paper(m,Settings()),Paper(c,Settings())
            self.assertEqual((a.base_mode,a.ladder_profile,a.allowed_side),(b.base_mode,b.ladder_profile,b.allowed_side))
            self.assertFalse(b.enabled);self.assertTrue(b.usa_only)
            b.start();r=Paper(c,Settings());r.restore_state(copy.deepcopy(b.state()));self.assertTrue(r.enabled)
        for g,n in [('usa',8),('continuous',260),('usa_long',8),('long',48),('short',28),('all',268),('3m',67),('restored',16)]:
            self.assertEqual(sum(group_matches(m,g) for m in MODES),n)
    def test_signals_and_close_boundary(self):
        for cls,m in ((Paper,'always'),(DepthPaper,'always_depth')):
            e=cls(m+USA_SUFFIX,Settings());e.start()
            t=ms('2026-12-09T09:39');e.bars=[[100.,105.,95.,101.]]*5;e.minute=t//60000-1;e.bar=[100.,105.,95.,101.];e.skip_first=False
            with patch('paper.pattern_at',return_value=(1,95.,105.)):
                e.tick(t,105.,t);self.assertIsNone(e.pending);self.assertIsNone(e.watch)
                t+=60000;e.tick(t,105.,t);self.assertEqual(e.pending['kind'],'entry')
            def quote(t):
                return e.quote_depth(t,[(100.,100.)],[(105.,100.)],t,1) if isinstance(e,DepthPaper) else e.quote(t,100.,105.,100.,100.,t)
            self.assertEqual(quote(t+300)['event'],'entry')
            close=ms('2026-12-09T16:00');e.promote_exit('manual',close,100.)
            self.assertEqual(quote(close+300)['event'],'exit')
            e.pending=dict(kind='entry',due=close,side=1);quote(close);self.assertIsNone(e.pending)
    def test_mask_and_pending_at_close(self):
        first=datetime(2026,12,9,15,55,tzinfo=NY);mask=backtest_mask(first,10)
        np.testing.assert_array_equal(mask,[True]*5+[False]*5)
        a=np.tile([100.,105.,99.,101.],(10,1));sig=np.zeros(10,dtype=np.int8);sig[3]=1;lo=np.full(10,98.);hi=np.full(10,104.)
        self.assertEqual(backtest(a,a,sig,lo,hi,1,1,0.,0.,0.,1000.,.02,.001,7.,1,True,False,mask)[3],0)
        sig[:]=0;sig[2]=1
        self.assertGreater(backtest(a,a,sig,lo,hi,1,1,0.,0.,0.,1000.,.02,.001,7.,1,True,False,mask)[3],0)
        sig[:]=0;sig[3]=1
        self.assertEqual(backtest_tr(a,a,sig,lo,hi,1,0.,0.,0.,1000.,.02,True,False,False,False,False,.002,False,0,.1,mask)[3],0)
