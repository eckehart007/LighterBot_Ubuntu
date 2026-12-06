import sys, unittest, tempfile, os, json, sqlite3, subprocess
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
from paper import Paper, Settings
from depth import DepthPaper, OrderBook, entry_sweep

class TestDepth(unittest.TestCase):
 def engine(self, mode='profit_depth', side=1, **kw):
  e=DepthPaper(mode,Settings(**kw)); e.start()
  e.pending=dict(kind='entry',due=1300,side=side,stop=9900 if side==1 else 10100,pattern='Hammer',signal_price=10000,signal_ms=1000)
  return e
 def test_snapshot_delta_gap(self):
  b=OrderBook(); b.apply(dict(type='subscribed/order_book',timestamp=1000,order_book=dict(nonce=10,bids=[dict(price='9999',size='1')],asks=[dict(price='10000',size='2')])))
  b.apply(dict(type='update/order_book',timestamp=1050,order_book=dict(nonce=12,begin_nonce=10,bids=[],asks=[dict(price='10000',size='0'),dict(price='10001',size='3')])))
  self.assertEqual(b.levels(), ([(9999.,1.)],[(10001.,3.)]))
  with self.assertRaises(ValueError): b.apply(dict(type='update/order_book',timestamp=1100,order_book=dict(nonce=14,begin_nonce=11,bids=[],asks=[])))
 def test_no_fill_before_latency(self):
  e=self.engine(); self.assertIsNone(e.quote_depth(1300,[(9999,1)],[(10000,1)],1299,1)); self.assertIsNone(e.position)
 def test_multi_level_full(self):
  e=self.engine(); r=e.quote_depth(1300,[(9999,1)],[(10000,.04),(10000.25,.04),(10000.5,.04)],1300,1)
  self.assertEqual(r['event'],'entry'); p=e.position; self.assertEqual(len(p['entry_fills']),3); self.assertGreater(p['fill_fraction'],.999); self.assertLessEqual(p['qty']*p['entry'],1000+1e-8); self.assertLessEqual(p['qty']*(p['entry']-p['stop']),20+1e-8)
 def test_partial_and_slip(self):
  e=self.engine(); r=e.quote_depth(1300,[(9999,1)],[(10000,.06),(10000.51,1)],1300,1); self.assertEqual(r['event'],'entry'); self.assertAlmostEqual(e.position['qty'],.06); self.assertAlmostEqual(e.position['fill_fraction'],.6)
 def test_reject_below_half(self):
  e=self.engine(); r=e.quote_depth(1300,[(9999,1)],[(10000,.04),(10001,1)],1300,1); self.assertEqual(r['rejection']['reason'],'insufficient_depth_within_slippage'); self.assertIsNone(e.position); self.assertEqual(e.rejected,1)
 def test_short_fee_risk(self):
  e=self.engine(side=-1,fee_pct=.1,extra_slip_pct=.001); e.pending['stop']=10050
  r=e.quote_depth(1300,[(10000,.03),(9999.8,1)],[(10001,1)],1300,1); self.assertEqual(r['event'],'entry'); p=e.position; self.assertLessEqual(p['qty']*p['entry']*1.001,1000+1e-8); self.assertLessEqual(p['qty']*(p['stop']-p['entry']),20+1e-8); self.assertLess(p['target'],p['entry'])
 def test_partial_exit_and_no_double_count(self):
  e=self.engine(fee_pct=.1); e.quote_depth(1300,[(9999,1)],[(10000,1)],1300,1); p=e.position.copy()
  e.pending=dict(kind='exit',due=1600,signal_price=9800,signal_ms=1300,reason='stop')
  r=e.quote_depth(1600,[(9800,.04)],[(9801,1)],1600,2); self.assertEqual(r['event'],'partial_exit'); self.assertAlmostEqual(e.position['qty'],p['qty']-.04)
  self.assertIsNone(e.quote_depth(1900,[(9800,.04)],[(9801,1)],1900,3))
  r=e.quote_depth(2000,[(9799,1)],[(9801,1)],2000,4); self.assertEqual(r['event'],'exit'); self.assertIsNone(e.position); self.assertEqual(e.trades,1); self.assertAlmostEqual(e.balance,1000+r['trade']['pnl']); self.assertAlmostEqual(r['trade']['qty'],p['qty'])
 def test_depth_trailing_same(self):
  for mode,expected in [('always_depth',99.5),('profit_depth',98)]:
   e=DepthPaper(mode,Settings());e.position={'side':1,'entry':101,'stop':98};e.close_bar([100,101,99.5,100]);self.assertEqual(e.position['stop'],expected)
 def test_original_reject_unchanged(self):
  e=Paper('profit',Settings());e.start();e.pending=dict(kind='entry',due=1300,side=1,stop=9900,pattern='Hammer',signal_price=10000,signal_ms=1000)
  r=e.quote(1300,9999,10000,1,.04,1300);self.assertEqual(r['rejection']['reason'],'insufficient_top_level_size')

if __name__=='__main__': unittest.main()
