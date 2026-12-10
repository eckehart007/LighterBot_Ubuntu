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
    s=await app.status();assert s['version']=='1.3.19-secure-combined' and s['paper_only']
    assert len(s['accounts'])==264 and len({a['display_name'] for a in s['accounts']})==264
    assert all(not a['enabled'] for a in s['accounts'])
    r=await app.control_group('japan','start');assert r['selected']==16 and len(r['changed'])==16
    assert all(e.enabled==group_matches(e.mode,'japan') for e in app.engines.values())
    r=await app.control_group('all','close');assert r['flat'] and len(r['changed'])==264
    r=await app.control_group('new','start');assert r['selected']==264
    r=await app.control_group('new','stop');assert r['flat'] and all(not e.enabled for e in app.engines.values())
    r=await app.control_group('new','reset',confirm=True);assert r['selected']==264 and r['flat']
    assert not any(x[0]=='reset' for x in app.writer.ops)
    assert all(not e.enabled for e in app.engines.values())
asyncio.run(test())
'''
        with tempfile.TemporaryDirectory() as d:
            env=dict(os.environ,LIGHTERBOT_DATA=d,LIGHTERBOT_OFFLINE='1',LIGHTERBOT_LEGACY_TEST='0',NUMBA_DISABLE_JIT='1',PYTHONPATH=str(Path(__file__).resolve().parents[1]/'server'))
            subprocess.run([sys.executable,'-c',code],env=env,check=True,timeout=30)
if __name__=='__main__':unittest.main()
