"""Offline app tests with a stub writer; not SQLite writer integration."""
import os, sys, tempfile, subprocess, unittest
from pathlib import Path

class DirectionApiTest(unittest.TestCase):
    def test_api_and_backtest_dispatch(self):
        code=r'''
import sys, types, asyncio
from concurrent.futures import Future
from datetime import datetime
from unittest.mock import patch
import numpy as np
class Writer:
    error=None
    def __init__(self,*a): self.ops=[]
    def submit(self,ops,ack=False):
        self.ops.extend(ops)
        if ack:
            f=Future(); f.set_result(None); return f
    def stats(self): return {'healthy':True}
sys.modules['storage']=types.SimpleNamespace(StorageWriter=Writer,StorageError=type('StorageError',(Exception,),{}))
import app
from paper import ORIGINAL_MODES, MODES, split_direction
from depth import DepthPaper
async def test():
    assert len((await app.status())['accounts'])==268
    assert len(app.engines)==268
    from paper import TrendPaper
    from research import TREND_MODES
    assert sum(isinstance(e,TrendPaper) for e in app.engines.values())==60
    assert app.engines['trend_early_slip001_short_only_15m'].regime_key=='15m_ma'
    assert set(TREND_MODES).issubset(app.engines)
    # New measurements must survive entry -> state -> completed trade -> execution.
    from analytics import MarketRegime
    app.regimes=MarketRegime((i*60000,*([100+i*.01]*4)) for i in range(105))
    now=105*60000
    measurement=app.make_engine('always');measurement.start()
    measurement.pending=dict(kind='entry',due=now,side=1,stop=99,pattern='Hammer',signal_price=100,signal_ms=now-300)
    event=measurement.quote(now,100,100,100,100,now)
    x=app.enrich_execution(measurement,event,now,100,100,now)
    assert x['entry_regime']['1m_ma']['regime']=='strong_bullish'
    assert measurement.state()['position']['entry_regime']['1m_ma']['ma100']>100
    measurement.promote_exit('manual',now+1,100); due=measurement.pending['due']
    event=measurement.quote(due,100,100,100,100,due)
    x=app.enrich_execution(measurement,event,due,100,100,due)
    assert event['trade']['entry_regime']['1m_ma']['regime']=='strong_bullish'
    assert event['trade']['exit_regime']['1m_ma']['regime']=='strong_bullish'
    assert x['exit_regime']['1m_ma']['ma50']>100
    for m in MODES:
        assert isinstance(app.engines[m],DepthPaper)==split_direction(m)[0].endswith('_depth')
    e=app.engines['bearish_harami_close_depth_short_only']; e.risk_halt={'reason':'drawdown'}
    r=await app.control_group('all','start');assert len(r['changed'])==267 and r['risk_halted_skipped']==[e.mode]
    assert not e.enabled
    assert len([x for x in app.writer.ops if x[0]=='state'])==267
    r=await app.control_group('long','stop');assert len(r['changed'])==48
    assert sum(x.enabled for x in app.engines.values())==219
    await app.control('profit_transition_long_only','start')
    assert app.engines['profit_transition_long_only'].enabled
    await app.control('profit_transition_long_only','stop')
    await app.control('profit_transition_long_only','reset')
    assert not app.engines['profit_transition_long_only'].enabled
    assert app.engines['profit'].enabled
    # Guard reset before changing any selected accounts or writing to the queue.
    from fastapi import HTTPException
    async def blocked(status,**kwargs):
        before=len(app.writer.ops)
        try: await app.control_group('all','reset',**kwargs)
        except HTTPException as ex: assert ex.status_code==status
        else: raise AssertionError('reset should have been blocked')
        assert len(app.writer.ops)==before
    await blocked(400)
    await blocked(409,confirm=True)
    e=app.engines['profit']
    # Supply a proper paper position using the regular entry function for serialization.
    e.pending=dict(kind='entry',due=0,side=1,stop=99,pattern='Hammer',signal_price=100,signal_ms=0)
    assert e.quote(0,100,100,100,100,0)['event']=='entry'
    r=await app.control_group('all','close');assert len(r['changed'])==268
    assert all(not x.enabled for x in app.engines.values())
    assert e.pending['reason']=='manual' and e.position
    await blocked(409,confirm=True)
    due=e.pending['due'];assert e.quote(due,100,100,100,100,due)['event']=='exit'
    app.engines['profit'].balance=1042
    before=len(app.writer.ops)
    r=await app.control_group('all','reset',confirm=True)
    assert len(r['changed'])==268 and len(app.writer.ops)-before==268
    assert sum(op[0]=='reset' for op in app.writer.ops[before:])==0
    assert all(x.balance==app.cfg.capital and not x.enabled and x.risk_halt is None for x in app.engines.values())
    r=await app.control_group('all','start');assert len(r['changed'])==268
    await app.control_group('all','stop')
    r=await app.control_group('usa','start');assert len(r['changed'])==8
    assert all(e.enabled==e.usa_only for e in app.engines.values())
    r=await app.control_group('usa_long','stop');assert len(r['changed'])==8
    r=await app.control_group('usa','stop');assert r['selected']==8
    # New group resets only the 16 restored accounts, without deleting trade history.
    app.engines['profit'].balance=1042
    app.engines['profit'].start()
    app.engines['profit_long_only'].balance=997
    before=len(app.writer.ops)
    r=await app.control_group('restored','reset',confirm=True)
    assert len(r['changed'])==16 and len(app.writer.ops)-before==16
    assert all(op[0]=='state' for op in app.writer.ops[before:])
    assert app.engines['profit'].balance==1042 and app.engines['profit'].enabled
    assert app.engines['profit_long_only'].balance==1000 and not app.engines['profit_long_only'].enabled
    r=await app.control_group('restored','start');assert len(r['changed'])==16
asyncio.run(test())
a=np.tile([100.,105.,95.,101.],(10,1)); d=datetime(2026,1,1)
sig=np.array([0,1,-1,1,-1,1,-1,1,-1,0],dtype=np.int8); lo=np.ones(10)*95; hi=np.ones(10)*105
# Verify every mode dispatches to the same backtest arguments as its parent,
# except for the signal direction. Return valid synthetic result tuples.
def run(mode):
    with patch.object(app,'load_dataset',return_value=(a,d,d,1.)), patch.object(app,'patterns',return_value=(sig,lo,hi)), patch.object(app,'extended_patterns',return_value=(sig,lo,hi)), patch.object(app,'profitable_patterns',return_value=(sig,lo,hi)), patch.object(app,'backtest',return_value=(1000,0,0,0,0,0,0,0)) as base, patch.object(app,'backtest_tr',return_value=(1000,0,0,0,0,0,0,0,0,0,0,False)) as tr:
        result=app.run_test(app.BacktestRequest(mode=mode),app.cfg)
        f=tr if tr.called else base
        return f is tr,f.call_args.args,result['results'][0]
for m in ORIGINAL_MODES:
    is_tr,args,_=run(m)
    for suffix,side in (('_long_only',1),('_short_only',-1)):
        t,b,r=run(m+suffix)
        assert t==is_tr
        np.testing.assert_array_equal(b[2],np.where(sig==side,sig,0))
        assert args[5:]==b[5:]
        assert r['direction']==('long' if side==1 else 'short')
with patch.object(app,'load_dataset',return_value=(a,d,d,1.)), patch.object(app,'patterns',return_value=(sig,lo,hi)), patch.object(app,'extended_patterns',return_value=(sig,lo,hi)), patch.object(app,'backtest_tr',return_value=(1000,0,0,0,0,0,0,0,0,0,0,False)):
    result=app.run_test(app.BacktestRequest(mode='ladder_compare'),app.cfg)
    assert len(result['results'])==24 and sum('aggressive' in x['mode'] for x in result['results'])==6
'''
        with tempfile.TemporaryDirectory() as d:
            env=dict(os.environ,LIGHTERBOT_DATA=d,LIGHTERBOT_OFFLINE='1',LIGHTERBOT_LEGACY_TEST='1',NUMBA_DISABLE_JIT='1',PYTHONPATH=str(Path(__file__).resolve().parents[1]/'server'))
            subprocess.run([sys.executable,'-c',code],env=env,check=True,timeout=30)
