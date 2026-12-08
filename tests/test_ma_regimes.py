import json, sqlite3, tempfile, unittest
from pathlib import Path
from analytics import MarketRegime, multi_regime, analytics, to_csv, MULTI_TF

class MultiRegimeTests(unittest.TestCase):
    def make(self,step):
        return MarketRegime((i*60000,*([100+i*step]*4)) for i in range(105))
    def test_six_known_states(self):
        for step,expected in ((.01,'strong_bullish'),(-.01,'strong_bearish'),(.004,'bullish'),(-.004,'bearish'),(0,'sideways')):
            with self.subTest(expected=expected):
                d=self.make(step).snapshot(105*60000)[MULTI_TF]
                self.assertEqual(d['regime'],expected)
                self.assertAlmostEqual(d['ma20'],100+94.5*step)
                self.assertAlmostEqual(d['ma50'],100+79.5*step)
                self.assertAlmostEqual(d['ma100'],100+54.5*step)
        d=multi_regime([100.]*104+[102.],(.03,.02,.01),.1,105*60000,0.)
        self.assertEqual(d['regime'],'strong_bullish')
        # Short-term decline after steady rise leaves the MAs ordered but MA100 flat.
        d=multi_regime([100.]*80+[101.]*20+[96.]*5,(.03,.02,.01),.1,105*60000,0.)
        self.assertEqual(d['regime'],'transition')
    def test_warmup_stale_and_gap(self):
        r=self.make(.01)
        for t in (105*60000-1,107*60000):
            d=r.snapshot(t)[MULTI_TF];self.assertEqual(d['regime'],'unknown');self.assertIsNone(d['ma20'])
        r.append((106*60000,102,102,102,102));d=r.snapshot(107*60000)[MULTI_TF]
        self.assertEqual(d['regime'],'unknown');self.assertEqual(d['bars'],1)
        r=MarketRegime((i*60000,100,100,100,100) for i in range(104))
        self.assertEqual(r.snapshot(104*60000)[MULTI_TF]['regime'],'unknown')
        self.assertEqual(r.snapshot(104*60000)[MULTI_TF]['ma100'],100)
    def test_config_and_old_model(self):
        r=self.make(.01)
        self.assertEqual(r.snapshot(105*60000)['1m']['regime'],'bullish')
        r=MarketRegime(((i*60000,*([100+i*.01]*4)) for i in range(105)),slopes=(1,1,1),max_spread=1)
        self.assertEqual(r.snapshot(105*60000)[MULTI_TF]['regime'],'sideways')
        with self.assertRaises(ValueError):MarketRegime(slopes=(0,.02,.01))
    def test_report_and_legacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/'test.sqlite3'
            with sqlite3.connect(db) as c:
                c.executescript('CREATE TABLE trades(mode,payload);CREATE TABLE execution_events(mode,ts,payload);CREATE TABLE rejected_trades(mode,ts,payload);')
                entry=self.make(.01).snapshot(105*60000);exit=self.make(-.01).snapshot(105*60000)
                p=dict(side=1,entry_ms=1000,exit_ms=2000,pnl=2,entry_regime=entry,exit_regime=exit)
                c.execute('INSERT INTO trades VALUES (?,?)',('profit',json.dumps(p)))
                c.execute('INSERT INTO trades VALUES (?,?)',('profit',json.dumps(dict(side=1,entry_ms=1001,exit_ms=2001,pnl=-1,entry_regime={'1m':{'regime':'bullish'}}))))
            result=analytics(db,0,900000,15,'all','all','all',MULTI_TF,'regime',True)
            rows={r['bucket']:r for r in result['rows']}
            self.assertEqual(set(rows),{'strong_bullish','unknown'})
            self.assertEqual(rows['strong_bullish']['pnl'],2)
            self.assertAlmostEqual(rows['strong_bullish']['entry_ma20_mean'],entry[MULTI_TF]['ma20'])
            self.assertAlmostEqual(rows['strong_bullish']['exit_ma20_slope_pct_mean'],exit[MULTI_TF]['ma20_slope_pct'])
            self.assertIsNone(rows['unknown']['entry_ma20_mean'])
            self.assertIn('exit_ma20_slope_pct_mean',to_csv(result['rows']))
