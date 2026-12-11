import unittest,copy,json,tempfile,sqlite3
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from paper import Settings
from v320 import *
from active_registry import load_active
from v319 import NEW_MODES
class Tests320(unittest.TestCase):
 def secure(self):
    m=next(iter(SECURE));e=make(m,Settings());e.run_started_ms=1;e.start();return e
 def test_inventory(self):
    self.assertEqual(len(REMOVED),60);self.assertEqual(len(SPECS),7);self.assertEqual(len(ACTIVE_NEW),211)
    self.assertEqual(len(SECURE),2)
    for m in SPECS:
        e=make(m,Settings());self.assertEqual(e.balance,1100 if m in SECURE else 1000)
        self.assertEqual(e.base_mode,'profit_depth');self.assertEqual(e.cfg.rr,7)
        if e.spec.patterns:self.assertEqual(set(e.pattern_filter.values()),{'breakout'})
 def test_floor_steps_restore_and_restart(self):
    e=self.secure();now=1000000;e.balance=1121.99;e.mark(100,100,now);self.assertIsNone(e.cycle_floor)
    e.balance=1122;e.mark(100,100,now+1);self.assertEqual(e.cycle_floor,1120)
    e.balance=1125.9;e.mark(100,100,now+2);self.assertEqual(e.cycle_floor,1122)
    e.balance=1122;e.mark(100,100,now+3);self.assertFalse(e.enabled);self.assertEqual(e.completed_cycles,1)
    self.assertEqual(e.risk_halt['reason'],'secure_profit_cycle');t=e.halt_until_ms
    r=make(e.mode,Settings());r.restore_state(copy.deepcopy(e.state()));r.mark(100,100,t-1);self.assertFalse(r.enabled)
    r.mark(100,100,t);self.assertTrue(r.enabled);self.assertEqual(r.cycle_base,1122);self.assertEqual(r.peak,1125.9);self.assertEqual(r.entry_capital(),1000)
    self.assertEqual(r.state()['profit_reserve'],122)
 def test_manual_stop_no_restart(self):
    e=self.secure();e.balance=1122;e.mark(100,100,1000);e.balance=1120;e.mark(100,100,2000);e.stop();e.mark(100,100,e.halt_until_ms);self.assertFalse(e.enabled)
 def test_buffer_exhaustion(self):
    e=self.secure();e.balance=1000;e.mark(100,100,1000);self.assertEqual(e.risk_halt['reason'],'reserve_exhausted');self.assertFalse(e.enabled);self.assertFalse(e.auto_resume)
 def test_drawdown_overrides_cycle(self):
    e=self.secure();e.balance=1250;e.mark(100,100,1000);e.balance=1248;e.mark(100,100,2000);self.assertTrue(e.auto_resume);e.balance=1100;e.mark(100,100,3000);self.assertEqual(e.risk_halt['reason'],'max_drawdown');self.assertFalse(e.auto_resume)
 def test_actual_size_and_exit(self):
    e=self.secure();e.balance=1150;e.cycle_base=e.cycle_peak=1150;e.peak=1150;e.pending=dict(kind='entry',due=300,side=1,stop=99,pattern='Bullish Engulfing',signal_price=100,signal_ms=0)
    x=e.quote_depth(300,[(100.,100.)],[(100.,100.)],300,1);self.assertEqual(x['event'],'entry');self.assertAlmostEqual(e.position['qty']*e.position['entry'],1000)
    e.mark(102.2,102.2,1000);self.assertEqual(e.cycle_floor,1170)
    e.mark(102,102,2000);self.assertEqual(e.pending['reason'],'secure_profit_cycle');t=e.halt_until_ms
    x=e.quote_depth(2300,[(102.,5.)],[(102.,5.)],2300,2);self.assertEqual(x['event'],'partial_exit');self.assertEqual(e.completed_cycles,0)
    e.mark(102,102,t);self.assertFalse(e.enabled)
    x=e.quote_depth(t+300,[(102.,10.)],[(102.,10.)],t+300,3);self.assertEqual(x['event'],'exit');self.assertEqual(e.completed_cycles,1);self.assertIsNone(e.position);self.assertFalse(e.enabled)
    e.mark(102,102,t+301);self.assertTrue(e.enabled);self.assertAlmostEqual(e.balance,1170)
 def test_schedule(self):
    tz=ZoneInfo('Europe/Tallinn')
    for a,b in [('2026-12-12T16:34','2026-12-12T16:35'),('2026-12-12T16:35','2026-12-13T16:35'),('2027-03-27T18:00','2027-03-28T16:35')]:
        n=lambda s:int(datetime.fromisoformat(s).replace(tzinfo=tz).timestamp()*1000)
        self.assertEqual(next_restart(n(a)),n(b))
 def test_stats_threshold_freeze(self):
    e=make(next(m for m in SPECS if m not in SECURE),Settings());e.run_started_ms=1
    for n,v in enumerate([1000,998,1005,990,1010,980,1020],1):e.balance=v;e.mark(100,100,n)
    a=e.equity_stats;self.assertEqual(a['min_equity'],980);self.assertEqual(a['before']['0.5']['min_equity'],998);self.assertEqual(a['before']['1.0']['min_equity'],990);self.assertEqual(a['before']['2.0']['min_equity'],980)
    r=make(e.mode,Settings());r.restore_state(copy.deepcopy(e.state()));self.assertEqual(r.equity_stats,a)
 def test_manifest(self):
    with tempfile.TemporaryDirectory() as d:
        p=Path(d);(p/'active_v319.json').write_text(json.dumps({'version':'1.3.19','keep':['profit_depth_3m']}))
        db=sqlite3.connect(':memory:');db.execute('create table state(mode,payload)');m=next(iter(REMOVED));db.execute('insert into state values (?,?)',(m,json.dumps({'position':{'qty':1}})))
        with self.assertRaises(RuntimeError):load_active(p,db,['profit_depth_3m'],ACTIVE_NEW,REMOVED,NEW_MODES)
        self.assertFalse((p/'active_strategies.json').exists());db.execute('update state set payload=?',(json.dumps({'enabled':False}),));a=load_active(p,db,['profit_depth_3m'],ACTIVE_NEW,REMOVED,NEW_MODES);self.assertEqual(len(a),212);self.assertEqual(a,load_active(p,db,['profit_depth_3m'],ACTIVE_NEW,REMOVED,NEW_MODES))
if __name__=='__main__':unittest.main()
