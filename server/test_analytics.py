import unittest, sqlite3, tempfile, json
from pathlib import Path
from analytics import MarketRegime,analytics,to_csv
from paper import Paper,Settings
from depth import DepthPaper

class AnalyticsTests(unittest.TestCase):
    def test_regime(self):
        for step,expected in ((.1,'bullish'),(-.1,'bearish'),(0,'sideways')):
            r=MarketRegime((i*60000,*([1000+i*step]*4)) for i in range(1590))
            snapshot=r.snapshot(1590*60000)
            for k in ('1m','5m','15m'):self.assertEqual(snapshot[k]['regime'],expected)
            self.assertEqual(r.snapshot(1606*60000)['15m']['regime'],'unknown')
            r.append((1595*60000,1000,1000,1000,1000))
            self.assertEqual(r.snapshot(1596*60000)['1m']['regime'],'unknown')
    def test_no_lookahead_and_warmup(self):
        r=MarketRegime((i*60000,100,101,99,100) for i in range(104))
        self.assertEqual(r.snapshot(104*60000)['1m']['regime'],'unknown')
        r.append((104*60000,100,101,99,100))
        self.assertEqual(r.snapshot(105*60000)['1m']['regime'],'sideways')
        self.assertEqual(r.snapshot(105*60000-1)['1m']['regime'],'unknown')
    def test_top_level_retry(self):
        e=Paper('profit',Settings());e.start();e.pending=dict(kind='entry',due=0,side=1,stop=99,pattern='Hammer',signal_price=100,signal_ms=0)
        e.quote(0,100,100,100,100,0)
        e.promote_exit('manual',1,100);due=e.pending['due']
        self.assertIsNone(e.quote(due,100,101,0,100,due))
        event=e.quote(due+1,99,100,100,100,due+1)
        self.assertEqual(event['trade']['exit_diagnostics']['failed_attempts'],1)
        self.assertEqual(event['execution']['action'],'sell');self.assertEqual(event['execution']['order_diagnostics']['attempts'],2)
    def test_depth_retry(self):
        e=DepthPaper('profit_depth',Settings());e.start();e.pending=dict(kind='entry',due=0,side=-1,stop=101,pattern='Bearish Engulfing',signal_price=100,signal_ms=0)
        e.quote_depth(0,[(100,100)],[(100,100)],0,1)
        e.promote_exit('manual',1,100);due=e.pending['due'];e.pending['depth_used']={'100':[.1,.1]}
        self.assertIsNone(e.quote_depth(due,[(99,100)],[(100,.1)],due,2))
        event=e.quote_depth(due+1,[(99,100)],[(100,100)],due+1,3)
        self.assertEqual(event['trade']['exit_diagnostics']['failed_attempts'],1)
        self.assertEqual(event['execution']['action'],'buy')
    def test_report_and_legacy(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/'a.sqlite3'; c=sqlite3.connect(db)
            c.executescript('CREATE TABLE trades(mode,payload);CREATE TABLE execution_events(mode,ts,payload);CREATE TABLE rejected_trades(mode,ts,payload);')
            rg={'1m':{'regime':'bullish'}}
            p=dict(side=1,entry_ms=1000,exit_ms=2000,pnl=2,entry_regime=rg,exit_diagnostics=dict(attempts=2,failed_attempts=1,partial_fills=0,failure_reasons={'no_unconsumed_depth':1}))
            for m in ('profit','always'):
                c.execute('INSERT INTO trades VALUES (?,?)',(m,json.dumps(p)))
                c.execute('INSERT INTO execution_events VALUES (?,?,?)',(m,1000,json.dumps(dict(event='entry',side='long',entry_regime=rg))))
                c.execute('INSERT INTO execution_events VALUES (?,?,?)',(m,2000,json.dumps(dict(event='exit',side='long',entry_ms=1000,entry_regime=rg))))
                c.execute('INSERT INTO rejected_trades VALUES (?,?,?)',(m,1000,json.dumps(dict(side='long',reason='test',regime=rg))))
            c.commit();c.close()
            result=analytics(db,0,900000,15,'all','all','all','1m','regime',True)
            self.assertEqual(len(result['rows']),1);r=result['rows'][0]
            self.assertEqual((r['mode'],r['bucket'],r['pnl'],r['buy_fills'],r['sell_fills'],r['buy_rejected'],r['sell_failed_exits']),('combined','bullish',4,2,2,2,2))
            self.assertEqual(r['entry_reject_pct'],50)
            self.assertEqual(result['failure_reasons']['exit:no_unconsumed_depth'],2)
            self.assertIn('combined',to_csv(result['rows']))
            self.assertEqual(analytics(db,0,900000,60,'profit','short','all','1m')['rows'],[])
