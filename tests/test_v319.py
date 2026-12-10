import sys,unittest,copy,sqlite3,json
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
from paper import Settings,TrendPaper,MODES
from research import CandleFrame,TIMEFRAMES
from v319 import *
from upgrade_v319 import select
from warmup import recover,merge,missing_ranges
from session import group_matches

class NewModels(unittest.TestCase):
    def test_inventory(self):
        self.assertEqual((len(PATTERNS),len(LONG_MODELS),len(MIXED),len(NEW_MODES)),(93,144,27,264))
        self.assertEqual(len(set(LABELS.values())),264)
        for m in NEW_MODES:
            e=make_new(m,Settings());d=e.state();self.assertEqual(d['mode'],m);self.assertEqual(d['display_name'],label(m));self.assertFalse(e.enabled);self.assertEqual(e.balance,1000);self.assertTrue(group_matches(m,'new'))
    def test_secure_floors(self):
        self.assertEqual(secure_floor(1000,1000,2),995)
        self.assertIsNone(secure_floor(1000,1004.9,5));self.assertAlmostEqual(secure_floor(1000,1005,5),1000)
        self.assertIsNone(secure_floor(1000,1009.9,6));self.assertAlmostEqual(secure_floor(1000,1010,6),1005)
        for sp in range(1,11):
            floors=[f for p in range(1000,1060) if (f:=secure_floor(1000,p,sp)) is not None];self.assertEqual(floors,sorted(floors))
        self.assertEqual(secure_floor(1000,1020,9),1017.5);self.assertEqual(secure_floor(1000,1040,9),1038.5);self.assertEqual(secure_floor(1000,1050,10),1049.5)
    def test_secure_halt_restore_exit(self):
        m=next(m for m,s in PATTERNS.items() if s.sp==2);e=make_new(m,Settings());e.start();e.current_regime='strong_bullish';e.pending=dict(kind='entry',due=300,side=1,stop=99,pattern='Hammer',signal_price=100,signal_ms=0)
        self.assertEqual(e.quote_depth(300,[(100.,100.)],[(100.,100.)],300,1)['event'],'entry')
        e.mark(102,102,1000);self.assertAlmostEqual(e.peak,1020)
        e.mark(101.4,101.4,2000);self.assertFalse(e.enabled);self.assertEqual(e.risk_halt['reason'],'secure_profit');self.assertEqual(e.pending['reason'],'secure_profit')
        r=make_new(m,Settings());r.restore_state(copy.deepcopy(e.state()));self.assertFalse(r.enabled)
        t=r.quote_depth(2300,[(101.4,100.)],[(101.4,100.)],2300,2);self.assertEqual(t['event'],'exit');self.assertAlmostEqual(r.balance,1014)
        with self.assertRaises(ValueError):r.start()
    def test_trend_filter_union_and_japan(self):
        m=next(m for m,s in PATTERNS.items() if s.regimes==('strong_bullish','unknown') and not s.sp);e=make_new(m,Settings())
        for r in ('strong_bullish','unknown','bearish'):
            e.current_regime=r;self.assertEqual(e.permits_entry(1),r!='bearish')
        for t,allowed in [('08:59',False),('09:00',True),('12:00',True),('15:29',True),('15:30',False)]:
            ms=int(datetime.fromisoformat('2026-12-10T'+t).replace(tzinfo=ZoneInfo('Asia/Tokyo')).timestamp()*1000);self.assertEqual(japan_allowed(ms),allowed)
        j=next(m for m,s in PATTERNS.items() if s.session=='japan');self.assertTrue(group_matches(j,'japan'));self.assertFalse(group_matches(j,'continuous'))
    def test_long_logic_and_no_lookahead(self):
        for model in LONGS:
            n=255 if model.startswith('ribbon') else 205
            bars=[[100+i*.1]*4 for i in range(n)]
            self.assertEqual(long_flags(model,bars[:-1]),(None,False));self.assertEqual(long_flags(model,bars),(True,False))
        m=next(m for m,(model,short,tf,slip) in LONG_MODELS.items() if model=='early_v3_1' and short is None and tf==1 and slip==0)
        e=make_new(m,Settings());e.start();f=CandleFrame(1);f.bars=[[100]*4]*205;f.closed=(0,100,100,100,100);f.cache={};e.tick(1,100,1,f);self.assertIsNone(e.pending)
        f.bars=[[100+i*.1]*4 for i in range(205)];f.cache={};e.tick(1000,120,1000,f);self.assertIsNotNone(e.pending)
        self.assertIsNone(e.quote(1299,120,120,100,100,1299));self.assertEqual(e.quote(1300,120,120,100,100,1300)['event'],'entry')
        f.bars=[[120-i*.1]*4 for i in range(205)];f.cache={};e.tick(2000,100,2000,f);self.assertEqual(e.pending['kind'],'exit')
        self.assertEqual(e.quote(2300,100,100,100,100,2300)['event'],'exit')
    def test_mixed_priority_and_restore(self):
        m=next(m for m,(legs,slip) in MIXED.items() if len(legs)==1 and legs[0].tf==3 and legs[0].session=='continuous' and not slip)
        for preempt in (True,False):
            e=MixedPaper(m,Settings(),preempt);e.start();frames={tf:CandleFrame(tf) for tf in TIMEFRAMES};e.regime_short=e.regime_pattern='bullish';e.tick_all(0,100,0,frames)
            # Enter a pattern leg using the original depth execution path.
            e.pending=dict(kind='entry',due=300,side=1,stop=99,pattern='Hammer',signal_price=100,signal_ms=0,leg=0)
            self.assertEqual(e.quote_depth(300,[(100.,100.)],[(100.,100.)],300,1)['event'],'entry');self.assertEqual(e.position['leg'],0);self.assertTrue(e.depth_execution())
            e.regime_short=e.regime_pattern='strong_bearish';e.tick_all(1000,101,1000,frames)
            if not preempt:self.assertIsNone(e.pending);continue
            self.assertEqual(e.pending['reason'],'extended_short_priority');self.assertEqual(e.quote_depth(1300,[(101.,100.)],[(101.,100.)],1300,2)['event'],'exit');self.assertAlmostEqual(e.balance,1010);self.assertIsNone(e.position)
            e.tick_all(1400,101,1400,frames);self.assertEqual(e.pending['leg'],'short');self.assertFalse(e.depth_execution());self.assertIsNone(e.quote(1699,101,101,100,100,1699));self.assertEqual(e.quote(1700,101,101,100,100,1700)['event'],'entry');self.assertAlmostEqual(e.position['qty']*e.position['entry'],1010);self.assertEqual(e.position['leg'],'short')
            r=make_new(m,Settings());r.restore_state(copy.deepcopy(e.state()));self.assertEqual(r.active_leg(),'short');r.regime_short='transition';r.tick_all(2000,100,2000,frames);self.assertEqual(r.pending['reason'],'trend_end');self.assertEqual(r.quote(2300,100,100,100,100,2300)['event'],'exit');self.assertEqual(r.trades,2);self.assertAlmostEqual(r.balance,1020)
    def test_warmup_and_no_gap_bridge(self):
        rows=[(i*60000,100.,102.,99.,101.) for i in range(3900)]
        f=CandleFrame(15);self.assertTrue(f.seed(rows,3900*60000));self.assertEqual(len(f.bars),260);f.tick(3900*60000,103);self.assertIsNone(f.closed);self.assertEqual(f.bar,[103]*4)
        f.tick(3902*60000,103);self.assertTrue(f.gapped);self.assertEqual(f.bars,[])
        f=CandleFrame(15);self.assertFalse(f.seed(rows,3901*60000));self.assertEqual(f.bars,[])
        self.assertFalse(CandleFrame(1).seed(rows,3900*60000+10001))
        r=merge(rows,[(0,1,1,1,1)],3900);self.assertEqual(r[0],rows[0]);self.assertEqual(missing_ranges(rows,3900,3900),[])
    def test_pruning_no_history_deletion(self):
        c=sqlite3.connect(':memory:');c.executescript('create table config(id,payload);create table state(mode,payload);create table trades(id);insert into trades values(1);')
        for i,m in enumerate(MODES):
            x=dict(balance=1001 if i==0 else 999 if i==1 else 1000,equity=1001 if i==0 else 999 if i==1 else 1000,enabled=False,position=None,pending=None);c.execute('insert into state values(?,?)',(m,json.dumps(x)))
        d=select(c,True);self.assertEqual(d['keep'],[MODES[0]]);self.assertEqual(d['total'],265);self.assertEqual(c.execute('select count(*) from trades').fetchone()[0],1)
        x['position']={'qty':1};c.execute('update state set payload=? where mode=?',(json.dumps(x),MODES[-1]));self.assertRaises(ValueError,select,c,True)

if __name__=='__main__':unittest.main()
