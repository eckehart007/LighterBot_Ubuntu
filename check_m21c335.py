import os,sys,subprocess,tempfile
from pathlib import Path
if len(sys.argv)==1:
 with tempfile.TemporaryDirectory(prefix='paper335-m21c-check-') as d:
  env=dict(os.environ,LIGHTERBOT_DATA=d,LIGHTERBOT_OFFLINE='1',LIGHTERBOT_V335='1',LIGHTERBOT_KL='1',LIGHTERBOT_BEST8='1',LIGHTERBOT_SL20='1',LIGHTERBOT_LEGACY_TEST='0',NUMBA_DISABLE_JIT='1')
  env.pop('LIGHTERBOT_M21C',None)
  subprocess.run([sys.executable,__file__,'old'],env=env,check=True)
  env['LIGHTERBOT_M21C']='1'
  subprocess.run([sys.executable,__file__,'add'],env=env,check=True)
  subprocess.run([sys.executable,__file__,'restore'],env=env,check=True)
 print('PASS 74→75 migration, 21C independently starts and persists')
 sys.exit()
sys.path.insert(0,str(Path(__file__).parent/'server'))
import asyncio,app as a,study335 as s
from copy import deepcopy
from datetime import datetime,timezone
from types import SimpleNamespace
def frame(code,tf,t,side):
 bar=[100,100.1,99.9,100]
 return SimpleNamespace(bars=[bar]*260,closed=(t-tf*60000,*bar),bucket=t//(tf*60000),bar=bar,cache={},atr=lambda n:.2,detector=lambda extended:(code,99.9,100.1))
async def check():
 async with a.lifespan(a.app):
  now=1798404000000//3600000*3600000
  a.nowms=lambda:now
  orig=a.engines['v321_r29_opt21_48728'];best=a.engines[s.BEST8_MODE];sl=a.engines[s.SL20_IDS[0]]
  if sys.argv[1]=='old':
   assert len(a.engines)==74
   for e in (orig,best,sl):
    e.balance=1042.25;e.trades=3;e.run_started_ms=now-86400000;e.start()
    if e.capital_plan:e.capital_plan.settle(e.balance)
    await a.durable([a.state_op(e)])
   return
  assert len(a.engines)==75
  for e in (orig,best,sl):assert e.enabled and e.balance==1042.25 and e.trades==3 and e.run_started_ms==now-86400000
  e=a.engines[s.M21C_MODE]
  src=deepcopy(s.TESTS['v321_r29_opt21_48728']);new=deepcopy(s.TESTS[s.M21C_MODE])
  for k in ('name','kind','ref','display_rank','sim'):src.pop(k,None);new.pop(k,None)
  src['legs'][0]['leg']['patterns'].remove(1)
  assert src==new and e.capital_plan.mode=='rolling7'
  assert list(e.specs[0].patterns)==[2,-2,3,-3] and list(e.specs[3].patterns)==[1,2,-2,3,-3]
  if sys.argv[1]=='restore':
   assert e.enabled and e.run_started_ms==now
   return
  assert not e.enabled
  try:await a.control_group('study335m21c','start')
  except a.HTTPException as x:assert x.status_code==409
  else:raise AssertionError('Started on stale data')
  for m in (a.market,a.depth_market):m.update(connected=True,quote_ms=now)
  a.hourly.current=dict(end_ms=now,atr14_pct=1.1,chop14=35,er14=.4)
  src=[(now-i*60000,100,101,99,100) for i in range(3915,0,-1)]
  for f in a.frames.values():f.seed(src,now)
  old={m:x.enabled for m,x in a.engines.items() if m!=s.M21C_MODE}
  assert (await a.control_group('study335m21c','start'))['changed']==[s.M21C_MODE]
  assert {m:x.enabled for m,x in a.engines.items() if m!=s.M21C_MODE}==old
  # Exact leg selection, including 2m low-volatility Hammer retained.
  out=int(datetime(2026,12,27,15,tzinfo=timezone.utc).timestamp()*1000)
  usa=int(datetime(2026,12,28,15,tzinfo=timezone.utc).timestamp()*1000)
  for t,atr,chop,er,expected in [(out,1.1,35,.4,0),(out,.7,40,.4,0),(out,.6,55,.4,0),(usa,1.1,35,.4,1),(usa,1.1,55,.1,2)]:
   a.hourly.current=dict(end_ms=t//3600000*3600000,atr14_pct=atr,chop14=chop,er14=er)
   assert e.entry_leg(t)==orig.entry_leg(t)==expected,(t,atr,e.entry_leg(t),expected)
  for leg_i,code,expect in [(0,1,False),(0,2,True),(0,-2,True),(0,3,True),(0,-3,True),(3,1,True)]:
   x=a.make_engine(s.M21C_MODE);leg=x.legs[leg_i];leg.start()
   leg.refresh=lambda f:None;leg.hist=(0.,1. if code>0 else -1.)
   f=frame(code,leg.timeframe,out,1 if code>0 else -1);leg.tick(out,100,out,f)
   assert bool(leg.pending or leg.watch)==expect,(leg_i,code,leg.pending,leg.watch,leg.signal_event)
 print('PASS 21C exact clone, only 1m Hammer rejected; 2m Hammer retained and other slots untouched')
asyncio.run(check())
