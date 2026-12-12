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
    s=await app.status();assert s['version']=='1.3.22-main-regime-compound' and s['paper_only']
    assert len(s['accounts'])==234 and len({a['display_name'] for a in s['accounts']})==234
    assert all(not a['enabled'] for a in s['accounts'])
    main=[a for a in s['accounts'] if a.get('main_candidate')];assert len(main)==16 and [a['main_rank'] for a in main]==list(range(1,17))
    r=await app.control_group('main','start');assert r['selected']==16 and len(r['changed'])==16
    r=await app.control_group('main','stop');assert r['selected']==16 and len(r['changed'])==16
    assert all(a['balance']==1100 and a['trading_capital']==1000 and a['compound_mode']=='weekly' for a in main[9:])
    choice=await app.compound_choice('main',app.CompoundChoice(rolling7=True));assert len(choice['changed'])==16
    assert all(app.engines[m].capital_plan.mode=='rolling7' for m in choice['changed'])
    assert app.engines[choice['changed'][0]].balance==1000 # old account: no synthetic deposit
    r=await app.control_group('main','reset',confirm=True);assert r['selected']==16
    assert all(app.engines[m].balance==1100 and app.engines[m].capital_plan.mode=='rolling7' for m in choice['changed'])
    await app.control_group('main','start')
    try:await app.compound_choice('main',app.CompoundChoice(rolling7=False));raise AssertionError('Expected conflict')
    except app.HTTPException as exc:assert exc.status_code==409
    assert all(app.engines[m].capital_plan.mode=='rolling7' for m in choice['changed'])
    await app.control_group('main','stop')
    r=await app.control_group('japan','start');assert r['selected']==16 and len(r['changed'])==16
    assert all(e.enabled==group_matches(e.mode,'japan') for e in app.engines.values())
    r=await app.control_group('all','close');assert r['flat'] and len(r['changed'])==234
    r=await app.control_group('new','start');assert r['selected']==234
    r=await app.control_group('new','stop');assert r['flat'] and all(not e.enabled for e in app.engines.values())
    r=await app.control_group('new','reset',confirm=True);assert r['selected']==234 and r['flat']
    assert not any(x[0]=='reset' for x in app.writer.ops)
    assert all(not e.enabled for e in app.engines.values())
asyncio.run(test())
'''
        with tempfile.TemporaryDirectory() as d:
            env=dict(os.environ,LIGHTERBOT_DATA=d,LIGHTERBOT_OFFLINE='1',LIGHTERBOT_LEGACY_TEST='0',NUMBA_DISABLE_JIT='1',PYTHONPATH=str(Path(__file__).resolve().parents[1]/'server'))
            subprocess.run([sys.executable,'-c',code],env=env,check=True,timeout=30)
if __name__=='__main__':unittest.main()
