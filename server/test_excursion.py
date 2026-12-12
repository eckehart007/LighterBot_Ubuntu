import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
from paper import Paper, Settings
from depth import DepthPaper

class ExcursionTests(unittest.TestCase):
    def enter(self, mode, side, **settings):
        e=(DepthPaper if mode.endswith('_depth') else Paper)(mode,Settings(**settings))
        e.start()
        e.pending=dict(kind='entry',due=1300,side=side,stop=9900 if side==1 else 10100,
                       pattern='Hammer',signal_price=10000,signal_ms=1000)
        self.assertEqual(self.quote(e,1300,9999,10000)['event'],'entry')
        return e

    def quote(self,e,now,bid,ask,bid_size=10,ask_size=10,qt=None):
        qt=now if qt is None else qt
        if isinstance(e,DepthPaper):
            return e.quote_depth(now,[(bid,bid_size)],[(ask,ask_size)],qt,now)
        return e.quote(now,bid,ask,bid_size,ask_size,qt)

    def test_long_and_short_all_modes(self):
        for mode in ('profit','always','profit_depth','always_depth'):
            for side in (-1,1):
                with self.subTest(mode=mode,side=side):
                    e=self.enter(mode,side); p=e.position; qty=p['qty']; entry=p['entry']
                    self.assertAlmostEqual(p['mfe_usdc'],0)
                    self.assertAlmostEqual(p['mae_usdc'],-qty)
                    good=entry+side*25; bad=entry-side*10
                    self.quote(e,1400,good if side==1 else good-1,good+1 if side==1 else good)
                    self.quote(e,1500,bad if side==1 else bad-1,bad+1 if side==1 else bad)
                    self.assertAlmostEqual(p['mfe_usdc'],25*qty)
                    self.assertAlmostEqual(p['mae_usdc'],-10*qty)
                    self.assertEqual(p['mfe_ms'],1400); self.assertEqual(p['mae_ms'],1500)
                    self.assertAlmostEqual(p['mfe_pct'],100*25/entry)
                    # No observation from an invalid stale quote.
                    self.quote(e,5000,20000,20001,qt=1000)
                    self.assertAlmostEqual(p['mfe_usdc'],25*qty)
                    e.pending=dict(kind='exit',due=5300,signal_price=entry,signal_ms=5000,reason='stop')
                    x=entry-side*3
                    r=self.quote(e,5300,x if side==1 else x-1,x+1 if side==1 else x)['trade']
                    self.assertAlmostEqual(r['pnl'],-3*qty)
                    self.assertAlmostEqual(r['giveback_usdc'],28*qty)
                    self.assertFalse(r['mfe_mae_interrupted'])
                    self.assertAlmostEqual(r['mae_usdc'],-10*qty)

    def test_fees_and_slippage(self):
        e=self.enter('profit',1,fee_pct=.1,extra_slip_pct=.01);p=e.position
        self.quote(e,1400,10030,10031)
        px=10030*(1-.0001)
        expected=p['qty']*(px-p['entry'])-p['entry_fee']-p['qty']*px*.001
        self.assertAlmostEqual(p['mfe_usdc'],expected)

    def test_partial_exit_realized_plus_remaining(self):
        e=self.enter('always_depth',1);p=e.position;initial=p['qty']
        e.pending=dict(kind='exit',due=1600,signal_price=9980,signal_ms=1300,reason='stop')
        self.assertEqual(self.quote(e,1600,9980,9981,bid_size=.04)['event'],'partial_exit')
        self.assertAlmostEqual(p['exit_gross'],-.8)
        self.quote(e,1700,10040,10041)
        self.assertAlmostEqual(p['mfe_usdc'],-.8+(initial-.04)*40)
        self.assertAlmostEqual(p['mfe_pct'],100*p['mfe_usdc']/(initial*p['entry']))
        result=self.quote(e,1900,9950,9951)['trade']
        self.assertAlmostEqual(result['pnl'],-.8-(initial-.04)*50)
        self.assertAlmostEqual(result['mae_usdc'],result['pnl'])
        self.assertAlmostEqual(result['giveback_usdc'],result['mfe_usdc']-result['pnl'])

    def test_legacy_and_interrupted_positions(self):
        e=self.enter('profit',1);p=e.position
        for key in list(p):
            if key.startswith(('mfe','mae')): del p[key]
        e.interrupt_excursion()
        self.quote(e,1400,10010,10011)
        self.assertTrue(p['mfe_mae_interrupted'])
        self.assertEqual(p['mfe_mae_observed_from_ms'],1400)
        v=p['mfe_usdc'];e.gap()
        self.assertEqual(p['mfe_usdc'],v)
        self.assertTrue(p['mfe_mae_interrupted'])

    def test_final_depth_execution_can_be_worse_than_mark(self):
        e=self.enter('profit_depth',1); p=e.position;initial=p['qty']
        e.pending=dict(kind='exit',due=1600,signal_price=9990,signal_ms=1300,reason='stop')
        result=e.quote_depth(1600,[(9990,.01),(9900,1)],[(9991,1)],1600,2)['trade']
        self.assertAlmostEqual(result['pnl'],-.01*10-(initial-.01)*100)
        self.assertAlmostEqual(result['mae_usdc'],result['pnl'])

if __name__=='__main__': unittest.main()
