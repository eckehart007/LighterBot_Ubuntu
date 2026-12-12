import sys, unittest, copy
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'server'));sys.path.insert(0,str(ROOT/'tools'))
from paper import Paper,Settings,MODES,ORIGINAL_MODES,split_direction
from depth import DepthPaper
from research import NEW_MODES,TIMEFRAMES,ADAPTIVE,CandleFrame,atr14,mode_id
from session import group_matches
from replay_signals import replay
from analytics import MarketRegime,MULTI_TF

class ResearchTests(unittest.TestCase):
    def make(self,m):return (DepthPaper if split_direction(m)[0].endswith('_depth') else Paper)(m,Settings())
    def warm(self,m,regime='unknown'):
        e=self.make(m);e.start();e.current_regime=regime;e.bars=[[100.,103.,97.,100.] for i in range(20)];return e
    def signal(self,e,code):
        with patch('paper.extended_pattern_at',return_value=(code,97.,103.)),patch('paper.pattern_at',return_value=(code,97.,103.)):
            e.close_bar([100.,103.,97.,100.])
    def test_inventory(self):
        self.assertEqual(len(NEW_MODES),14);self.assertEqual(len(ORIGINAL_MODES),34);self.assertEqual(len(set(MODES)),268)
        for tf in TIMEFRAMES:
            self.assertEqual(sum(group_matches(m,f'{tf}m') for m in MODES),67)
            for m,(parent,regime,allowed) in NEW_MODES.items():
                e=self.make(mode_id(m,tf));p=self.make(parent)
                self.assertEqual(e.timeframe,tf);self.assertEqual(e.base_mode,p.base_mode);self.assertEqual(e.ladder_profile,p.ladder_profile);self.assertEqual(type(e),type(p));self.assertEqual(e.regime_filter,regime);self.assertFalse(e.enabled)
        from research import RESTORED_MODES
        from session import session_of
        self.assertEqual(sum(session_of(m)=="usa" for m in MODES),8)
        for m in ORIGINAL_MODES:
            self.assertEqual(m+'_long_only' in MODES,m+'_long_only' in RESTORED_MODES);self.assertNotIn(m+'_short_only',MODES)
    def test_shared_frame_alignment_gap_and_cache(self):
        for tf in TIMEFRAMES:
            f=CandleFrame(tf);closed=[]
            for i in range(4*tf+1):
                f.tick(i*60000,100+i);f.tick(i*60000+100,99+i)
                # Second tick doesn't emit an additional bar.
                self.assertIsNone(f.closed)
            f=CandleFrame(tf)
            for i in range(4*tf+1):
                f.tick(i*60000,100+i)
                if f.closed:closed.append(f.closed)
            self.assertEqual([x[0] for x in closed],[tf*60000,2*tf*60000,3*tf*60000]);self.assertEqual(closed[0][1:],(100+tf,100+2*tf-1,100+tf,100+2*tf-1))
            f.tick((4*tf+2)*60000,100);self.assertTrue(f.gapped);self.assertEqual(f.bars,[])
        f=CandleFrame(3);f.bars=[[100,103,97,100]]*20
        with patch('research.extended_pattern_at',return_value=(1,97,103)) as detector:
            self.assertEqual(f.detector(True),f.detector(True));detector.assert_called_once()
        self.assertEqual(f.atr(14),6)
    def test_hybrid_close_and_breakout(self):
        for code,style in [(1,'breakout'),(-9,'close')]:
            e=self.warm('hammer_harami_hybrid_depth');self.signal(e,code)
            self.assertEqual(e.watch['entry_style'],style)
            e.tick(60000,100,1000)
            if style=='breakout':
                self.assertIsNone(e.pending);e.tick(60001,103,1001)
            self.assertIsNotNone(e.pending);self.assertEqual(e.pending['entry_style'],style)
            self.assertEqual(e.pending['side'],1 if code>0 else -1)
        e=self.warm('hammer_harami_hybrid_depth');self.signal(e,2);self.assertIsNone(e.watch);self.assertEqual(e.signal_event['reason'],'pattern_filter')
    def test_whitelists_and_adaptive_filters(self):
        for mode,allowed in [('hammer_breakout_depth_long_only',{1:'breakout'}),('bearish_harami_close_depth_short_only',{-9:'close'}),('profitable_patterns_v2_depth',{1:'breakout',7:'close',-9:'close',4:'close',-14:'breakout',-5:'breakout'})]:
            for code in (1,7,-9,4,-14,-5,2,-3):
                e=self.warm(mode);self.signal(e,code)
                self.assertEqual(e.watch is not None,code in allowed,(mode,code))
                if e.watch:self.assertEqual(e.watch['entry_style'],allowed[code])
        for mode,style in [('trend_adaptive_patterns_breakout_depth','breakout'),('trend_adaptive_patterns_close_depth','close')]:
            for regime,allowed in ADAPTIVE.items():
                for code in (1,7,11,2,-3,-9,-14):
                    e=self.warm(mode,regime);self.signal(e,code);self.assertEqual(e.watch is not None,code in allowed,(mode,regime,code))
                    if e.watch:self.assertEqual(e.watch['entry_style'],style)
    def test_fixed_regimes(self):
        for m,(parent,regime,_) in NEW_MODES.items():
            if regime is None:continue
            code=-9 if parent=='profitable_patterns_close_depth' else 1
            e=self.warm(m,regime);self.signal(e,code);self.assertIsNotNone(e.watch,m)
            e=self.warm(m,'bearish' if regime!='bearish' else 'bullish');self.signal(e,code);self.assertIsNone(e.watch,m)
    def test_filter_at_fill_and_exit_not_gated(self):
        for m in ('profit_transition','all_patterns_close_sideways_depth'):
            e=self.warm(m,'transition' if m=='profit_transition' else 'sideways');self.signal(e,1)
            e.tick(60000,103,1000);self.assertIsNotNone(e.pending);q=e.pending;due=q['due']
            def quote(t,px):return e.quote_depth(t,[(px,1000.)],[(px,1000.)],t,1) if isinstance(e,DepthPaper) else e.quote(t,px,px,1000.,1000.,t)
            e.current_regime='bearish';self.assertEqual(quote(due,q['signal_price'])['event'],'entry_skipped');self.assertIsNone(e.position)
            e.current_regime=e.regime_filter;self.signal(e,1);e.tick(60001,103,2000);q=e.pending;due=q['due'];self.assertEqual(quote(due,q['signal_price'])['event'],'entry')
            e.current_regime='bearish';e.promote_exit('manual',due+1,100);self.assertEqual(quote(e.pending['due'],100)['event'],'exit')
    def test_experiments_both_entry_models_and_restore(self):
        for m in ('profit','all_patterns_close_depth','profit_depth'):
            for side in (1,-1):
                e=self.warm(m);e.experiment.update(atr14_mult=1.5,rr=3,trailing=False);self.signal(e,side)
                q=e.watch;self.assertAlmostEqual(q['stop_distance'],9)
                q.update(kind='entry',due=1300,signal_ms=1000,signal_price=100)
                e.pending=q;e.watch=None
                event=e.quote_depth(1300,[(100.,100.)],[(100.,100.)],1300,1) if isinstance(e,DepthPaper) else e.quote(1300,100,100,100,100,1300)
                self.assertEqual(event['event'],'entry');self.assertAlmostEqual(e.position['stop'],100-side*9);self.assertAlmostEqual(e.position['target'],100+side*27)
                stop=e.position['stop'];e.close_bar([100,120,99,110] if side==1 else [100,101,80,90]);self.assertEqual(e.position['stop'],stop)
                e2=self.make(m);e2.restore_state(copy.deepcopy(e.state()));self.assertEqual(e.experiment,e2.experiment);self.assertEqual(e2.position['stop_basis'],'atr14')
    def test_occupied_signal_is_auditable_and_replay_stop_first(self):
        e=self.warm('all_patterns_close_depth');e.position={'side':1,'entry':100,'stop':90};e.experiment['trailing']=False
        self.signal(e,1);self.assertIsNone(e.watch);self.assertEqual(e.signal_event['reason'],'position_open');self.assertIn('candidate',e.signal_event)
        event=dict(e.signal_event,bar_ms=0,settings=vars(e.cfg).copy(),signal_id='test')
        candles={60000:(100,100,100,100),120000:(100,110,90,100)}
        status,row=replay(e.mode,event,candles,cost_pct=0);self.assertEqual(status,'completed');self.assertEqual(row['exit_reason'],'stop');self.assertLess(row['pnl'],0)
    def test_three_min_regime_summary(self):
        r=MarketRegime((i*60000,100.,101.,99.,100.) for i in range(315))
        snap=r.snapshot(315*60000);self.assertEqual(snap['3m']['bars'],105);self.assertEqual(snap[MULTI_TF]['regime'],'sideways')

if __name__=='__main__':unittest.main()
