import json,unittest
from trading_costs import new_ledger,fill_cost,observe,summary,total

class TradingCostsTest(unittest.TestCase):
    def test_long_depth_spread_drift_reconciliation(self):
        c=fill_cost('buy',99,101,2,102.5,98,0.2,[dict(qty_btc=1,book_price=101,price=102),dict(qty_btc=1,book_price=102,price=103)])
        self.assertEqual(c['spread_usdc'],2);self.assertEqual(c['depth_usdc'],1);self.assertEqual(c['extra_slippage_usdc'],2);self.assertEqual(c['signal_drift_usdc'],4)
        self.assertAlmostEqual(total(c)+c['signal_drift_usdc'],2*(102.5-98)+.2)
    def test_short_top_level_and_favourable_drift(self):
        c=fill_cost('sell',99,101,2,98.9,97,0)
        self.assertAlmostEqual(total(c),2.2);self.assertEqual(c['signal_drift_usdc'],-6);self.assertEqual(c['depth_usdc'],0)
    def test_partial_exit_restart_reconciliation(self):
        l=new_ledger(10);p=dict(entry_ms=11,entry=101,entry_fee=.202)
        e=dict(action='buy',filled_qty_btc=2,fill_price=101)
        observe(l,'entry',p,None,e,99,101,dict(signal_price=100),.1)
        self.assertAlmostEqual(summary(l,0,True)['open_execution_cost_usdc'],2.202)
        e=dict(action='sell',filled_qty_btc=1,fill_price=105)
        observe(l,'partial_exit',p,None,e,105,107,dict(signal_price=106),.1)
        l=json.loads(json.dumps(l))
        t=dict(p,pnl=10-.202-.212,exit_fee=.212)
        e=dict(action='sell',filled_qty_btc=1,fill_price=107)
        observe(l,'exit',t,t,e,107,109,dict(signal_price=108),.1)
        r=summary(l,1,False);self.assertEqual(r['closed_trades'],1);self.assertAlmostEqual(r['execution_cost_usdc'],4.414);self.assertAlmostEqual(r['gross_mid_pnl_usdc'],14);self.assertAlmostEqual(r['net_pnl_usdc'],9.586);self.assertIsNone(r['funding_pnl_usdc']);self.assertIsNone(r['open_execution_cost_usdc']);self.assertAlmostEqual(t['trading_costs']['execution_cost_usdc'],r['execution_cost_usdc'])
    def test_legacy_and_invalid_not_fabricated(self):
        l=new_ledger(10);p=dict(entry_ms=1,entry=101,entry_fee=0,pnl=1,exit_fee=0)
        self.assertTrue(summary(l,5,True)['open_untracked'])
        observe(l,'exit',p,p,dict(action='sell',filled_qty_btc=1,fill_price=102),102,104,dict(signal_price=103),0)
        r=summary(l,6,False);self.assertEqual(r['untracked_closed_trades'],6);self.assertIsNone(r['execution_cost_usdc']);self.assertEqual(r['invalid_fills'],0)
        observe(l,'entry',p,None,dict(action='buy',filled_qty_btc=1,fill_price=101),99,101,None,0)
        self.assertEqual(l['invalid_fills'],1);self.assertIsNone(l['active'])
    def test_fee_mismatch_excludes_round_trip(self):
        l=new_ledger(0);p=dict(entry_ms=1,entry=101,entry_fee=0,pnl=1,exit_fee=1)
        observe(l,'entry',p,None,dict(action='buy',filled_qty_btc=1,fill_price=101),99,101,dict(signal_price=100),0)
        observe(l,'exit',p,p,dict(action='sell',filled_qty_btc=1,fill_price=102),102,104,dict(signal_price=103),0)
        self.assertEqual(l['closed_trades'],0);self.assertEqual(l['invalid_fills'],1)
