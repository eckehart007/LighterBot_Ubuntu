import os,sys,subprocess,tempfile
from pathlib import Path
if len(sys.argv)==1:
 with tempfile.TemporaryDirectory(prefix='paper335-m21d-check-') as d:
  env=dict(os.environ,LIGHTERBOT_DATA=d,LIGHTERBOT_OFFLINE='1',LIGHTERBOT_V335='1',LIGHTERBOT_KL='1',LIGHTERBOT_BEST8='1',LIGHTERBOT_SL20='1',LIGHTERBOT_M21C='1',LIGHTERBOT_LEGACY_TEST='0',NUMBA_DISABLE_JIT='1')
  env.pop('LIGHTERBOT_M21D',None)
  for phase in ('old','add','restore'):
   if phase!='old':env['LIGHTERBOT_M21D']='1'
   subprocess.run([sys.executable,__file__,phase],env=env,check=True)
 print('PASS 75→76 additive migration, original account starts preserved and 21D independently persists')
 sys.exit()
sys.path.insert(0,str(Path(__file__).parent/'server'))
import asyncio,app as a,study335 as s
from copy import deepcopy
from datetime import datetime,timezone

def set_hour(t,atr=1.1,chop=35,er=.4):
 a.hourly.current=dict(end_ms=t//3600000*3600000,atr14_pct=atr,chop14=chop,er14=er)
def snap(e,t,one='transition',three='transition',five='transition',two='transition'):
 a.set_regime(e,{f'{tf}m_ma':dict(regime=r,asof_ms=t//(tf*60000)*tf*60000) for tf,r in ((1,one),(2,two),(3,three),(5,five))})
async def check():
 async with a.lifespan(a.app):
  now=1798404000000//3600000*3600000;a.nowms=lambda:now
  orig=a.engines['v321_r35_m21a'];c=a.engines[s.M21C_MODE]
  if sys.argv[1]=='old':
   assert len(a.engines)==75
   for e in (orig,c):
    e.balance=1042.25;e.trades=3;e.run_started_ms=now-86400000;e.start();e.capital_plan.settle(e.balance)
    await a.durable([a.state_op(e)])
   return
  assert len(a.engines)==76
  for e in (orig,c):assert e.enabled and e.balance==1042.25 and e.trades==3 and e.run_started_ms==now-86400000
  e=a.engines[s.M21D_MODE]
  old=deepcopy(s.TESTS['v321_r35_m21a']);new=deepcopy(s.TESTS[s.M21D_MODE])
  for k in ('name','kind','ref','entry_pattern_regimes'):old.pop(k,None);new.pop(k,None)
  assert old==new and e.capital_plan.mode=='rolling7'
  if sys.argv[1]=='restore':
   assert e.enabled and e.run_started_ms==now
   return
  assert not e.enabled
  try:await a.control_group('study335m21d','start')
  except a.HTTPException as x:assert x.status_code==409
  else:raise AssertionError('Started on stale data')
  for m in (a.market,a.depth_market):m.update(connected=True,quote_ms=now)
  set_hour(now)
  src=[(now-i*60000,100,101,99,100) for i in range(3915,0,-1)]
  for f in a.frames.values():f.seed(src,now)
  old={m:(x.enabled,x.run_started_ms,x.trades) for m,x in a.engines.items() if m!=s.M21D_MODE}
  assert (await a.control_group('study335m21d','start'))['changed']==[s.M21D_MODE]
  assert {m:(x.enabled,x.run_started_ms,x.trades) for m,x in a.engines.items() if m!=s.M21D_MODE}==old
  assert not (await a.control_group('study335m21d','start'))['changed']
  out=int(datetime(2026,12,27,15,tzinfo=timezone.utc).timestamp()*1000)
  usa=int(datetime(2026,12,28,15,tzinfo=timezone.utc).timestamp()*1000)
  for r in ('transition','sideways','strong_bullish','strong_bearish','bullish','bearish','unknown'):
   expected=r not in ('bullish','bearish','unknown')
   set_hour(out);snap(e,out,one=r,three='bullish')
   assert orig.entry_leg(out)==0 and e.entry_leg(out)==(0 if expected else None)
   set_hour(usa);snap(e,usa,one='bullish',three=r)
   assert orig.entry_leg(usa)==1 and e.entry_leg(usa)==(1 if expected else None)
   set_hour(usa,chop=55,er=.1);snap(e,usa,one=r,three=r,five=r)
   assert e.entry_leg(usa)==orig.entry_leg(usa)==2
  set_hour(out);snap(e,out,one='transition');assert e.entry_leg(out)==0
  e.watch={'side':1};e.watch_leg=0;e.pending={'kind':'entry','leg':0,'due':out}
  snap(e,out,one='bearish');assert not e.clear_outside_session(out) and e.watch is None and e.pending is None
  # Open position and pending exit must still route to original leg on restrictive regime.
  e.position={'leg':0};e.pending={'kind':'exit','leg':0};e.clear_outside_session(out)
  assert e.active_leg()==0 and e.pending['kind']=='exit' and e.position['leg']==0
  e.position=None;e.pending=None
  snap(e,out-120000,one='transition');assert e.entry_leg(out) is None
  set_hour(out,atr=.59);snap(e,out,one='transition',two='transition');assert e.entry_leg(out)==orig.entry_leg(out)==None
  set_hour(out,atr=.60);assert e.entry_leg(out)==0
 print('PASS exact 21A clone, per-leg SMA regime gate, BB exemption, entry cancellation, open exits preserved, stale gate, 2m contradiction unchanged')
asyncio.run(check())
