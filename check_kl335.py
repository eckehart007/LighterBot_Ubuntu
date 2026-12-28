"""Offline-only additive migration and real strategy gate fixture."""
import os,sys,subprocess,tempfile,json,time
from pathlib import Path
if len(sys.argv)==1:
 with tempfile.TemporaryDirectory(prefix='paper335kl-check-') as d:
  env=dict(os.environ,LIGHTERBOT_DATA=d,LIGHTERBOT_OFFLINE='1',LIGHTERBOT_V335='1',LIGHTERBOT_LEGACY_TEST='0',NUMBA_DISABLE_JIT='1')
  env.pop('LIGHTERBOT_KL',None)
  subprocess.run([sys.executable,__file__,'old'],env=env,check=True)
  env['LIGHTERBOT_KL']='1'
  subprocess.run([sys.executable,__file__,'add'],env=env,check=True)
  subprocess.run([sys.executable,__file__,'restore'],env=env,check=True)
 print('PASS 62→69 additive migration/readiness/independent start and restart')
 sys.exit()
sys.path.insert(0,str(Path(__file__).parent/'server'))
import asyncio,app as a,study335 as s
from types import SimpleNamespace
import sqlite3
async def check():
 async with a.lifespan(a.app):
  now=1798404000000//3600000*3600000
  a.nowms=lambda:now
  if sys.argv[1]=='old':
   assert len(a.engines)==62
   # Identifiable preexisting enabled state and separate historical trade row.
   e=a.engines['v321_r29_m38'];e.balance=1042.25;e.trades=3;e.run_started_ms=now-86400000;e.start()
   bar=[100,100.1,99.9,100]
   frame=SimpleNamespace(bars=[bar]*260,closed=(now-900000,*bar),bucket=now//900000,bar=bar,cache={},atr=lambda n:.2,detector=lambda extended:(2,99.9,100.1))
   e.tick_all(now,100,now,{15:frame});due=e.pending['due'];r=e.quote_depth(due,[(99.999,50)],[(100.001,50)],due,1)
   assert r['event']=='entry';e.balance=1042.25
   await a.durable([a.state_op(e)])
   return
  assert len(a.engines)==69 and len(s.KL_IDS)==2 and len(s.NEW_IDS)==7
  e=a.engines['v321_r29_m38']
  assert e.enabled and e.balance==1042.25 and e.trades==3 and e.run_started_ms==now-86400000
  assert e.position and abs(e.position['entry']-100.001)<1e-8 and e.position['qty']>0
  assert len(set(a.ACTIVE_MODES))==69 and set(a.ACTIVE_MODES)==set(a.engines)
  if sys.argv[1]=='restore':
   assert all(a.engines[m].enabled for m in s.NEW_IDS)
   return
  assert not any(a.engines[m].enabled for m in s.NEW_IDS)
  try:await a.control_group('study335kl','start')
  except a.HTTPException as x:assert x.status_code==409
  else:raise AssertionError('KL started on stale data')
  for m in (a.market,a.depth_market):m.update(connected=True,quote_ms=now)
  a.hourly.current=dict(end_ms=now,atr14_pct=1.1,chop14=35,er14=.4)
  src=[(now-i*60000,100,101,99,100) for i in range(3915,0,-1)]
  for f in a.frames.values():f.seed(src,now)
  old={m:x.enabled for m,x in a.engines.items() if m not in s.NEW_IDS}
  r=await a.control_group('study335kl','start')
  assert set(r['changed'])==set(s.NEW_IDS)
  assert {m:x.enabled for m,x in a.engines.items() if m not in s.NEW_IDS}==old
  assert all(a.engines[m].run_started_ms==now for m in s.NEW_IDS)
  # Native close-depth filter uses only original 34 codes and shared policy.
  for m in s.KL_IDS:
   e=a.engines[m];leg=e.legs[0]
   assert len(leg.pattern_filter)==34 and not {1,-9,-3,-14}&set(leg.pattern_filter)
   assert abs(leg.experiment['atr14_mult']-1.6)<1e-12
   assert abs(leg.experiment['rr']-.1)<1e-12
   assert not leg.experiment['trailing']
   bar=[100,100.1,99.9,100]
   f=SimpleNamespace(bars=[bar]*260,closed=(now-900000,*bar),bucket=now//900000,bar=bar,cache={},atr=lambda n:.2,detector=lambda extended:(2,99.9,100.1))
   e.tick_all(now,100,now,{15:f});assert e.pending is not None
   due=e.pending['due'];r=e.quote_depth(due,[(99.999,50)],[(100.001,50)],due,1)
   assert r['event']=='entry' and abs(e.position['target']-e.position['entry']-.032)<1e-8
   # Don't persist artificial position into original test accounts.
   e.position=None;e.pending=None
  for code,n,sl,tp in [('i4',33,1.6,.16),('j3',32,1.6,.16),('j4',32,.8,.16),('j5',32,.3,.16),('j6',32,1.4,.4)]:
   e=a.engines['v321_r35_m38'+code];leg=e.legs[0]
   assert not hasattr(leg,'kl_gate') and len(leg.pattern_filter)==n
   assert not {1,-9,-3,-14,2}&set(leg.pattern_filter)
   assert (-2 in leg.pattern_filter)==(code=='i4')
   assert abs(leg.experiment['atr14_mult']-sl)<1e-12 and abs(leg.experiment['rr']*sl-tp)<1e-12
  e=a.engines['v321_r35_m38l'];e.position=None;e.pending=None
  a.kl_shadow.rows['2']['policy']['applied']=[.8,.4]
  bar=[100,100.1,99.9,100]
  f=SimpleNamespace(bars=[bar]*260,closed=(now,*bar),bucket=(now+900000)//900000,bar=bar,cache={},atr=lambda n:.2,detector=lambda extended:(2,99.9,100.1))
  e.tick_all(now+900000,100,now+900000,{15:f});assert e.pending['kl_sl_mult']==.8 and e.pending['kl_tp_mult']==.4
  a.kl_shadow.rows['2']['policy']['applied']=[1.4,.16]
  due=e.pending['due'];r=e.quote_depth(due,[(99.999,50)],[(100.001,50)],due,1)
  assert r['event']=='entry' and abs(e.position['entry']-e.position['stop']-.16)<1e-8 and abs(e.position['target']-e.position['entry']-.08)<1e-8
  assert e.position['kl_sl_mult']==.8 and e.position['kl_tp_mult']==.4
  e.position=None;e.pending=None
  print('PASS all five new fixed variant pattern sets and SL/TP')
asyncio.run(check())
