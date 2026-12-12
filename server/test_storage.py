import os, sys, tempfile, time, sqlite3, json, unittest, subprocess
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
from storage import StorageWriter, StorageError

SCHEMA='''CREATE TABLE state(mode TEXT PRIMARY KEY,payload TEXT);
CREATE TABLE trades(id INTEGER PRIMARY KEY,mode TEXT,payload TEXT);
CREATE TABLE rejected_trades(id INTEGER PRIMARY KEY,mode TEXT,ts INTEGER,payload TEXT);
CREATE TABLE execution_events(id INTEGER PRIMARY KEY,mode TEXT,ts INTEGER,payload TEXT);
CREATE TABLE quotes(ts INTEGER PRIMARY KEY,bid REAL,ask REAL);
CREATE TABLE candles(ts INTEGER PRIMARY KEY,o REAL,h REAL,l REAL,c REAL);
CREATE TABLE config(id INTEGER PRIMARY KEY,payload TEXT);'''

class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.path=Path(self.tmp.name)/'test.sqlite3'
        self.db=sqlite3.connect(self.path); self.db.execute('PRAGMA journal_mode=WAL'); self.db.executescript(SCHEMA)
        self.writer=StorageWriter(self.path); self.writer.start()
    def tearDown(self):
        self.db.rollback()
        try: self.writer.close()
        finally: self.db.close(); self.tmp.cleanup()
    def state(self, balance, trade=None, rejection=None, execution=None):
        return ('state','profit',{'balance':balance},trade,rejection,execution,123)
    def test_fifo_snapshot_and_atomic_reset(self):
        trade={'pnl':1,'fills':[{'qty':1}]}
        self.writer.submit([self.state(1001,trade,{'rejected_ms':100}, {'event':'entry'})])
        trade['fills'][0]['qty']=999
        self.writer.submit([self.state(1002,{'pnl':1})],ack=True).result(3)
        rows=self.db.execute('SELECT payload FROM trades ORDER BY id').fetchall()
        self.assertEqual(json.loads(rows[0][0])['fills'][0]['qty'],1)
        self.assertEqual(len(rows),2)
        self.assertEqual(json.loads(self.db.execute('SELECT payload FROM state').fetchone()[0])['balance'],1002)
        self.writer.submit([('reset','profit'),self.state(1000)],ack=True).result(3)
        self.assertEqual(self.db.execute('SELECT count(*) FROM trades').fetchone()[0],0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM rejected_trades').fetchone()[0],1)
        self.assertEqual(self.db.execute('SELECT count(*) FROM execution_events').fetchone()[0],1)
    def test_locked_database_does_not_block_producer(self):
        self.db.execute('BEGIN IMMEDIATE')
        t=time.perf_counter()
        ack=self.writer.submit([self.state(1001)],ack=True)
        elapsed=time.perf_counter()-t
        self.assertLess(elapsed,.1)
        time.sleep(.15)
        self.assertFalse(ack.done())
        self.db.rollback()
        ack.result(3)
        self.assertEqual(self.writer.stats()['jobs_committed'],1)
    def test_shutdown_drains(self):
        for i in range(50): self.writer.submit([('quote',i,10,11)])
        self.writer.submit([('candle',0,10,12,9,11)])
        self.writer.close()
        self.assertEqual(self.db.execute('SELECT count(*) FROM quotes').fetchone()[0],50)
        self.assertEqual(self.db.execute('SELECT count(*) FROM candles').fetchone()[0],1)

class ApiTest(unittest.TestCase):
    def test_offline_api_and_restore(self):
        code='''
from fastapi.testclient import TestClient
from app import app, engines, persist
import sqlite3, os, time
with TestClient(app) as c:
    assert len(c.get('/status').json()['accounts'])==268
    assert {'tr_hybrid_profit','tr_hybrid_profit_depth','atr5_profit','atr5_profit_depth','pattern_close_hybrid_depth','all_patterns_breakout_depth','all_patterns_close_depth','profitable_patterns_breakout_depth','profitable_patterns_close_depth'} <= engines.keys()
    assert c.get('/performance').json()['storage']['healthy']
    assert all(not e.enabled for e in engines.values())
    for mode in engines:
        assert c.post('/paper/'+mode+'/start').status_code==200
    e=engines['profit']; e.balance=1002; e.trades=1
    persist(e,trade={'pnl':2},rejection={'rejected_ms':1},execution={'event':'entry'})
    assert c.post('/paper/profit/stop').status_code==200
    assert c.get('/trades?mode=profit').json()[0]['pnl']==2
    assert c.get('/rejected?mode=profit').json()[0]['rejected_ms']==1
    assert c.get('/executions?mode=profit').json()[0]['event']=='entry'
    assert c.get('/market').status_code==200
    assert c.get('/rejected?mode=invalid').status_code==400
    # Lock DB while event loop stays responsive and writer queues a state write.
    db=sqlite3.connect(os.path.join(os.environ['LIGHTERBOT_DATA'],'lighterbot.sqlite3'))
    db.execute('BEGIN IMMEDIATE'); persist(e); time.sleep(.06)
    t=time.perf_counter(); assert c.get('/status').status_code==200
    assert time.perf_counter()-t < .25
    db.rollback(); db.close()
    assert c.post('/paper/profit/reset').status_code==200
    assert len(c.get('/trades?mode=profit').json())==1
    assert len(c.get('/rejected?mode=profit').json())==1
    e=engines['always']; e.balance=987.5; persist(e)
'''
        with tempfile.TemporaryDirectory() as d:
            env=dict(os.environ,LIGHTERBOT_DATA=d,LIGHTERBOT_OFFLINE='1',LIGHTERBOT_LEGACY_TEST='1',PYTHONPATH=str(Path(__file__).resolve().parents[1]/'server'))
            subprocess.run([sys.executable,'-c',code],env=env,check=True,timeout=30)
            subprocess.run([sys.executable,'-c',"from app import engines; assert engines['always'].balance==987.5; assert len(engines)==268; assert engines['always'].enabled; assert not engines['profit'].enabled"],env=env,check=True,timeout=30)

if __name__=='__main__': unittest.main()
