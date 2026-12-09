import sys, unittest, copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
from paper import TrendPaper, Settings, MODES
from research import TREND_MODES, TIMEFRAMES,mode_id
from analytics import MarketRegime
from session import group_matches

class TrendTest(unittest.TestCase):
    def observe(self,e,r,t,p=100):
        e.current_regime=r;e.tick(t,p,t)
    def enter(self,e,r,t=1000):
        self.observe(e,'transition',t-1);self.observe(e,r,t)
        self.assertIsNotNone(e.pending)
        self.assertIsNone(e.quote(t+299,100,100,100,100,t+299))
        self.assertEqual(e.quote(t+300,100,100,100,100,t+300)['event'],'entry')
    def test_inventory(self):
        self.assertEqual(len(TREND_MODES),15);self.assertEqual(len(MODES),268)
        for tf in TIMEFRAMES:
            self.assertEqual(sum(group_matches(m,f'{tf}m') for m in MODES),67)
            for m,(style,side,slip) in TREND_MODES.items():
                e=TrendPaper(mode_id(m,tf),Settings())
                self.assertIn(e.mode,MODES);self.assertEqual(e.regime_key,f'{tf}m_ma');self.assertEqual((e.trend_style,e.allowed_side,e.effective_slip_pct),(style,side,slip));self.assertFalse(e.enabled)
    def test_extended_and_early(self):
        for style in ('extended','early'):
            for direction,side in (('bullish',1),('bearish',-1)):
                e=TrendPaper('trend_'+style,Settings());e.start()
                self.observe(e,'transition',0);self.observe(e,direction,1000)
                self.assertEqual(e.pending is not None,style=='early')
                self.observe(e,'strong_'+direction,2000)
                due=e.pending['due'];self.assertEqual(e.quote(due,100,100,100,100,due)['event'],'entry')
                self.assertEqual(e.position['side'],side);self.assertIsNone(e.position['stop']);self.assertIsNone(e.position['target'])
                self.observe(e,direction,3000);self.assertIsNone(e.pending)
                self.observe(e,'transition',4000);self.assertEqual(e.pending['reason'],'trend_end')
                self.assertEqual(e.quote(4300,100,100,100,100,4300)['event'],'exit')
    def test_slippage_both_fills_and_equity(self):
        for side,word,reg in ((1,'long','bullish'),(-1,'short','bearish')):
            e=TrendPaper(f'trend_early_slip0025_{word}_only',Settings());e.start();self.enter(e,reg)
            fill=100*(1+side*.00025);ex=100*(1-side*.00025)
            self.assertAlmostEqual(e.position['entry'],fill);self.assertAlmostEqual(e.equity(100,100),1000+side*1000/fill*(ex-fill))
            self.observe(e,'sideways',2000);tr=e.quote(2300,100,100,100,100,2300)['trade']
            self.assertAlmostEqual(tr['exit'],ex);self.assertAlmostEqual(tr['pnl'],side*1000/fill*(ex-fill));self.assertEqual(tr['extra_slippage_pct'],.025)
    def test_no_reentry_or_pattern_on_existing_trend(self):
        e=TrendPaper('trend_early',Settings());e.start();self.observe(e,'bullish',0);self.observe(e,'strong_bullish',1000);self.assertIsNone(e.pending)
        self.observe(e,'sideways',2000);self.observe(e,'bullish',3000)
        self.assertEqual(e.quote(3300,100,100,0,0,3300)['rejection']['reason'],'insufficient_top_level_size')
        self.observe(e,'strong_bullish',4000);self.assertIsNone(e.pending)
    def test_filter_stale_and_reversal(self):
        e=TrendPaper('trend_extended',Settings());e.start();self.observe(e,'transition',0);self.observe(e,'strong_bullish',1000)
        e.current_regime='bullish';self.assertEqual(e.quote(1300,100,100,100,100,1300)['rejection']['reason'],'entry_filter_changed')
        self.enter(e,'strong_bullish',2000);self.observe(e,'strong_bearish',4000)
        self.assertEqual(e.pending['kind'],'exit');self.assertEqual(e.deferred['side'],-1)
        self.assertEqual(e.quote(4300,100,100,100,100,4300)['event'],'exit');self.assertEqual(e.pending['side'],-1)
        self.assertEqual(e.quote(4600,100,100,100,100,4600)['event'],'entry')
        e.current_regime='unknown';e.quote(5000,100,100,100,100,5000);self.assertEqual(e.pending['reason'],'trend_end')
    def test_risk_halt_restart(self):
        e=TrendPaper('trend_early',Settings());e.start();self.enter(e,'bullish')
        e.quote(2000,89,89,100,100,2000);self.assertFalse(e.enabled);self.assertIsNotNone(e.risk_halt);self.assertEqual(e.pending['reason'],'max_drawdown')
        restored=TrendPaper(e.mode,Settings());restored.restore_state(copy.deepcopy(e.state()));restored.current_regime='bullish';self.assertFalse(restored.enabled)
        self.assertEqual(restored.quote(2400,89,89,100,100,2400)['event'],'exit');self.assertIsNone(restored.position)
    def test_timeframes_completed_and_stale(self):
        for tf in TIMEFRAMES:
            n=105*tf;r=MarketRegime((i*60000,*([100+i*.01]*4)) for i in range(n-1))
            self.assertEqual(r.snapshot((n-1)*60000)[f'{tf}m_ma']['regime'],'unknown')
            r.append(((n-1)*60000,*([100+(n-1)*.01]*4)))
            self.assertEqual(r.snapshot(n*60000)[f'{tf}m_ma']['regime'],'strong_bullish')
            self.assertEqual(r.snapshot((n+tf)*60000+10001)[f'{tf}m_ma']['regime'],'unknown')
            r.append(((n+tf)*60000,*([101.]*4)))
            self.assertEqual(r.snapshot((n+tf+1)*60000)[f'{tf}m_ma']['regime'],'unknown')
