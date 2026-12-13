import copy, unittest
from paper import Settings
from research import CandleFrame
from v321 import MAIN_MODES, USA_COMBOS, make, bollinger_reversal, SPECS, NO_STAR
from hourly_regime import hourly,HOUR
from test_v321 import OPEN,END,BEFORE,queue,fill,ms

A,B=MAIN_MODES[16:18]
def snapshot(t,a=1.1,c=55.,e=.2):
    hourly.current=dict(end_ms=t//HOUR*HOUR,atr14_pct=a,chop14=c,er14=e)

def frames():
    fs={t:CandleFrame(t) for t in (1,2,3,5,15)}
    for f in fs.values():f.bucket=1;f.bar=[100.]*4
    return fs

def history(side=1):
    rows=[[100+i%2,101+i%2,99+i%2,100+i%2] for i in range(20)]
    return rows+([[99.3,100.3,98.,100.]] if side==1 else [[101.7,103.,100.7,101.]])

class MainUSATest(unittest.TestCase):
    def tearDown(self):hourly.current=None;hourly.error='test'
    def test_inventory(self):
        self.assertEqual(list(USA_COMBOS.values())[:6],[.5,.25,.5,.5,.25,.25]);self.assertEqual(len(MAIN_MODES),33)
        for m in (A,B):
            p=make(m,Settings());self.assertEqual(p.specs[0],SPECS[MAIN_MODES[15]].legs[0]);self.assertEqual(p.specs[0].patterns,NO_STAR)
            self.assertEqual(p.balance,1100);self.assertEqual(p.entry_capital(),1000);self.assertFalse(p.enabled);self.assertEqual(p.cfg.max_drawdown_pct,10.)
            self.assertEqual(p.legs[1].experiment['rr'],2.);self.assertEqual(p.legs[2].experiment['rr'],USA_COMBOS[m]);self.assertEqual(p.legs[1].allowed_side,-1)
    def test_gate_thresholds_and_boundaries(self):
        p=make(A,Settings())
        cases=[(.9,60,.2,1),(.899,60,.2,None),(1.4,50,.199,2),(1.40001,55,.199,None),(.9,49.99,.1,None),(.9,50,.1,2),(.9,61,.2,None),(1.,None,.1,None)]
        for a,c,e,w in cases:
            snapshot(OPEN,a,c,e);self.assertEqual(p.entry_leg(OPEN),w,(a,c,e))
        snapshot(BEFORE,e=.2);self.assertEqual(p.entry_leg(BEFORE),0)
        snapshot(BEFORE,e=.1);self.assertIsNone(p.entry_leg(BEFORE))
        snapshot(END,e=.2);self.assertEqual(p.entry_leg(END),0)
        sat=ms('2026-12-12','11:00');snapshot(sat,e=.2);self.assertEqual(p.entry_leg(sat),0)
        holiday=ms('2026-12-25','11:00');snapshot(holiday,e=.2);self.assertEqual(p.entry_leg(holiday),0)
        self.assertIsNone(p.entry_leg(OPEN));hourly.current=None;self.assertIsNone(p.entry_leg(OPEN))
    def test_ema_warmup_direction(self):
        p=make(A,Settings());x=p.legs[1];f=CandleFrame(3)
        f.bars=[[100.]*4]*20;x.refresh(f);self.assertFalse(x.permits_entry(-1))
        f.bars=[[100-i*.1]*4 for i in range(30)];f.cache={};x.refresh(f);self.assertTrue(x.permits_entry(-1));self.assertFalse(x.permits_entry(1))
        p.invalidate_signals();self.assertFalse(x.permits_entry(-1))
        f.bars=[[100+i*.1]*4 for i in range(30)];f.cache={};x.refresh(f);self.assertFalse(x.permits_entry(-1))
    def test_bb_math_and_no_lookahead(self):
        self.assertIsNone(bollinger_reversal(history()[:-1]));self.assertEqual(bollinger_reversal(history(1)),(1,98.,100.3));self.assertEqual(bollinger_reversal(history(-1)),(-1,100.7,103.))
        self.assertIsNone(bollinger_reversal([[100.]*4]*21))
        self.assertIsNone(bollinger_reversal(history()[:-1]+[[100.,103.,98.,100.]]))
        self.assertIsNone(bollinger_reversal(history()[:-1]+[[98.,99.,97.,98.5]]))
    def test_bb_signal_fill_rr_and_exit_across_regime(self):
        for mode,rr in USA_COMBOS.items():
            for side in (1,-1):
                p=make(mode,Settings());p.start();snapshot(OPEN,e=.1);fs=frames();f=fs[5];f.bars=history(side);f.closed=(OPEN-300000,*f.bars[-1]);price=f.bars[-1][3]
                p.tick_all(OPEN,price,OPEN,fs);self.assertEqual(p.pending['leg'],2);self.assertEqual(p.pending['side'],side);stop=p.pending['stop'];f.closed=None
                r=fill(p,OPEN+300,price);self.assertEqual(r['event'],'entry');self.assertEqual(p.position['leg'],2);self.assertAlmostEqual(p.position['target'],price+rr*(price-stop));self.assertEqual(p.position['experiment']['rr'],rr)
                t=OPEN+HOUR;snapshot(t,e=.3);self.assertEqual(p.entry_leg(t),1);self.assertEqual(p.active_leg(),2)
                # Restoring retains originating leg and target.
                q=make(mode,Settings());q.restore_state(copy.deepcopy(p.state()));self.assertEqual(q.active_leg(),2)
                target=q.position['target'];q.tick_all(t,target,t,fs);self.assertEqual(q.pending['kind'],'exit');self.assertEqual(q.pending['leg'],2)
                r=fill(q,t+300,target);self.assertEqual(r['event'],'exit');self.assertEqual(r['trade']['entry_session'],'usa');self.assertEqual(q.session_stats['usa']['trades'],1);self.assertIsNone(q.position)
    def test_trend_target_and_pending_gate(self):
        p=make(A,Settings());snapshot(OPEN,e=.3);queue(p,1,OPEN,side=-1);p.legs[1].ema_side=-1
        self.assertEqual(fill(p,OPEN)['event'],'entry');self.assertEqual(p.position['target'],98.);self.assertEqual(p.position['leg'],1)
        p.promote_exit('manual',END,98);snapshot(END,e=.1);self.assertEqual(fill(p,END+300,98)['event'],'exit')
        snapshot(OPEN,e=.1);queue(p,2,OPEN);snapshot(OPEN,e=.3);self.assertIsNone(fill(p,OPEN));self.assertIsNone(p.pending)
        snapshot(OPEN,e=.3);queue(p,1,OPEN,side=-1);p.legs[1].ema_side=1;self.assertEqual(fill(p,OPEN)['event'],'entry_skipped');self.assertIsNone(p.position)
    def test_quote_clock_must_match(self):
        t=(OPEN//HOUR+1)*HOUR;snapshot(t,e=.1);p=make(B,Settings());queue(p,2,t-100)
        self.assertIsNone(p.quote_depth(t,[(100,100)],[(100,100)],t-1,1));self.assertIsNone(p.pending)
    def test_rolling_persists_and_risk_halt(self):
        p=make(B,Settings());p.configure_capital('rolling7');snapshot(OPEN,e=.1);queue(p,2,OPEN);fill(p,OPEN)
        p.mark(80.,80.,OPEN+500);self.assertIsNotNone(p.risk_halt);self.assertEqual(p.pending['kind'],'exit');self.assertEqual(p.pending['leg'],2)
        q=make(B,Settings());q.restore_state(copy.deepcopy(p.state()));self.assertEqual(q.capital_plan.mode,'rolling7');self.assertFalse(q.enabled);self.assertEqual(q.active_leg(),2)

if __name__=='__main__':unittest.main()
