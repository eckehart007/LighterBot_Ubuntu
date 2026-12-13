"""Offline endpoint routing tests. Storage writer is deliberately stubbed."""
import os,subprocess,sys,tempfile,unittest
from pathlib import Path
class V319ApiTest(unittest.TestCase):
    def test_api_new_inventory(self):
        code=r'''
import sys,types,asyncio
from concurrent.futures import Future
class Writer:
    error=None
    def __init__(self,*args):self.ops=[]
    def submit(self,ops,ack=False):
        self.ops.extend(ops)
        if ack:
            f=Future();f.set_result(None);return f
    def stats(self):return {'healthy':True}
sys.modules['storage']=types.SimpleNamespace(StorageWriter=Writer,StorageError=type('StorageError',(Exception,),{}))
import app
from v319 import PATTERNS,MIXED,LONG_MODELS,NEW_MODES,MixedPaper
from session import group_matches
async def test():
    s=await app.status();assert s['version']=='1.3.27-main33-sma-atr-cap' and s['paper_only']
    assert len(s['accounts'])==251 and len({a['display_name'] for a in s['accounts']})==251
    assert all(not a['enabled'] for a in s['accounts'])
    assert all(a['trading_costs']['funding_pnl_usdc'] is None and a['trading_costs']['net_pnl_usdc'] is None for a in s['accounts'])
    main=[a for a in s['accounts'] if a.get('main_candidate')];assert len(main)==33 and [a['main_rank'] for a in main]==list(range(1,34))
    assert all(a['total_return_pct']==0 and a['avg_daily_return_pct'] is None for a in main)
    r=await app.control_group('main','start');assert r['selected']==33 and len(r['changed'])==33
    r=await app.control_group('main','stop');assert r['selected']==33 and len(r['changed'])==33
    assert all(a['balance']==1100 and a['trading_capital']==1000 and a['compound_mode']=='weekly' for a in main[9:])
    choice=await app.compound_choice('main',app.CompoundChoice(rolling7=True));assert len(choice['changed'])==33
    assert all(app.engines[m].capital_plan.mode=='rolling7' for m in choice['changed'])
    assert app.engines[choice['changed'][0]].balance==1000 # old account: no synthetic deposit
    r=await app.control_group('main','reset',confirm=True);assert r['selected']==33
    assert all(app.engines[m].balance==1100 and app.engines[m].capital_plan.mode=='rolling7' for m in choice['changed'])
    await app.control_group('main','start')
    try:await app.compound_choice('main',app.CompoundChoice(rolling7=False));raise AssertionError('Expected conflict')
    except app.HTTPException as exc:assert exc.status_code==409
    assert all(app.engines[m].capital_plan.mode=='rolling7' for m in choice['changed'])
    await app.control_group('main','stop')
    r=await app.control_group('japan','start');assert r['selected']==16 and len(r['changed'])==16
    assert all(e.enabled==group_matches(e.mode,'japan') for e in app.engines.values())
    r=await app.control_group('all','close');assert r['flat'] and len(r['changed'])==251
    r=await app.control_group('new','start');assert r['selected']==251
    r=await app.control_group('new','stop');assert r['flat'] and all(not e.enabled for e in app.engines.values())
    r=await app.control_group('new','reset',confirm=True);assert r['selected']==251 and r['flat']
    assert not any(x[0]=='reset' for x in app.writer.ops)
    assert all(not e.enabled for e in app.engines.values())
    # Exercise live enrichment and durable payload with real depth-engine fills.
    from test_v321 import queue,fill,BEFORE
    from test_v323 import snapshot
    from v321 import MAIN_MODES
    e=app.engines[MAIN_MODES[18]];snapshot(BEFORE,.7,45,.3);e.start()
    # Use the same queued real fill helper as the V325 tests; enrich before persistence.
    queue(e,3,BEFORE,side=1)
    pending=e.pending
    ev=fill(e,BEFORE)
    assert ev['event']=='entry'
    x=app.enrich_execution(e,ev,e.position['entry_ms'],100,100,e.position['entry_ms'],pending)
    assert e.cost_ledger['active'] is not None, e.cost_ledger
    assert 'trading_costs' in x
    state=app.state_op(e)[2];assert state['cost_ledger']['active'] is not None
    # Close and reconcile the tracker with the engine net PnL.
    e.promote_exit('manual',BEFORE+100,100.5);pending=e.pending
    ev=fill(e,BEFORE+400,100.5);assert ev['event']=='exit'
    app.enrich_execution(e,ev,BEFORE+400,100.5,100.5,BEFORE+400,pending)
    r=app.account_state(e)['trading_costs'];assert r['closed_trades']==1 and r['invalid_fills']==0, r
    assert abs(r['net_pnl_usdc']-ev['trade']['pnl'])<1e-8
    assert abs(r['gross_mid_pnl_usdc']-r['net_pnl_usdc']-r['execution_cost_usdc'])<1e-8
asyncio.run(test())
'''
        with tempfile.TemporaryDirectory() as d:
            env=dict(os.environ,LIGHTERBOT_DATA=d,LIGHTERBOT_OFFLINE='1',LIGHTERBOT_LEGACY_TEST='0',NUMBA_DISABLE_JIT='1',PYTHONPATH=os.pathsep.join((str(Path(__file__).resolve().parents[1]/'server'),str(Path(__file__).resolve().parent))))
            subprocess.run([sys.executable,'-c',code],env=env,check=True,timeout=30)
if __name__=='__main__':unittest.main()
