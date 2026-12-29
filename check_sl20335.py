import os,sys,subprocess,tempfile
from pathlib import Path
if len(sys.argv)==1:
 with tempfile.TemporaryDirectory(prefix='paper335-sl20-check-') as d:
  env=dict(os.environ,LIGHTERBOT_DATA=d,LIGHTERBOT_OFFLINE='1',LIGHTERBOT_V335='1',LIGHTERBOT_KL='1',LIGHTERBOT_BEST8='1',LIGHTERBOT_LEGACY_TEST='0',NUMBA_DISABLE_JIT='1')
  env.pop('LIGHTERBOT_SL20',None)
  subprocess.run([sys.executable,__file__,'old'],env=env,check=True)
  env['LIGHTERBOT_SL20']='1'
  subprocess.run([sys.executable,__file__,'add'],env=env,check=True)
  subprocess.run([sys.executable,__file__,'restore'],env=env,check=True)
 print('PASS 70→74 additive migration and restoration of price-trailing stop')
 sys.exit()
sys.path.insert(0,str(Path(__file__).parent/'server'))
import asyncio,app as a,study335 as s
from types import SimpleNamespace
from strategy import EXTENDED_NAMES
from research import wilder
def mkframe(t,code,closed=True):
 bar=[100,100.1,99.9,100]
 return SimpleNamespace(bars=[bar]*260,closed=(t-900000,*bar) if closed else None,bucket=t//900000,bar=bar,cache={},atr=lambda n:.2,detector=lambda extended:(code,99.9,100.1))
async def check():
 async with a.lifespan(a.app):
  now=1798404000000//3600000*3600000
  a.nowms=lambda:now
  orig=a.engines['v321_r29_m38'];best=a.engines[s.BEST8_MODE]
  if sys.argv[1]=='old':
   assert len(a.engines)==70
   for e in (orig,best):
    e.balance=1042.25;e.trades=3;e.run_started_ms=now-86400000;e.start()
    if e.capital_plan:e.capital_plan.settle(e.balance)
    await a.durable([a.state_op(e)])
   return
  assert len(a.engines)==74
  for e in (orig,best):
   assert e.enabled and e.balance==1042.25 and e.trades==3 and e.run_started_ms==now-86400000
  fixed,trail,fixedtp,bothtp=[a.engines[m] for m in s.SL20_IDS]
  if sys.argv[1]=='restore':
   assert all(x.enabled for x in (fixed,trail,fixedtp,bothtp))
   assert bothtp.position and bothtp.position['tp_trail_peak']>bothtp.position['target'] and bothtp.position['tp_trail_retrace']>0
   assert trail.position and trail.position['stop']>trail.position['initial_stop']
   assert trail.position['target']>trail.position['entry']
   return
  assert not any(x.enabled for x in (fixed,trail,fixedtp,bothtp))
  try:await a.control_group('study335sl20','start')
  except a.HTTPException as x:assert x.status_code==409
  else:raise AssertionError('Started on stale data')
  for m in (a.market,a.depth_market):m.update(connected=True,quote_ms=now)
  a.hourly.current=dict(end_ms=now,atr14_pct=1.1,chop14=35,er14=.4)
  src=[(now-i*60000,100,101,99,100) for i in range(3915,0,-1)]
  for f in a.frames.values():f.seed(src,now)
  old={m:x.enabled for m,x in a.engines.items() if m not in s.SL20_IDS}
  r=await a.control_group('study335sl20','start');assert set(r['changed'])==set(s.SL20_IDS)
  assert {m:x.enabled for m,x in a.engines.items() if m not in s.SL20_IDS}==old
  for mode,sl,is_trail,is_tp in zip(s.SL20_IDS,(1.4,1.5,1.4,1.5),(False,True,False,True),(False,False,True,True)):
   for code in sorted(EXTENDED_NAMES):
    x=a.make_engine(mode);x.start();assert len(x.legs[0].pattern_filter)==38
    f=mkframe(now+900000,code)
    x.tick_all(now+900000,100,now+900000,{15:f});assert x.pending,code
    due=x.pending['due'];ev=x.quote_depth(due,[(99.999,50)],[(100.001,50)],due,1)
    assert ev['event']=='entry',(code,ev)
    p=x.position;side=p['side'];atr=wilder(f.bars[-100:],10)
    start,entry,target=p['stop'],p['entry'],p['target']
    assert abs(side*(entry-start)-sl*atr)<1e-8 and abs(side*(target-entry)-.20*atr)<1e-8
    price=entry+side*.10*atr;f=mkframe(due+100,code,False)
    x.tick_all(due+100,price,due+100,{15:f});p=x.position
    assert abs(p['stop']-(start+side*.10*atr if is_trail else start))<1e-8 and p['target']==target
    old_stop=p['stop'];x.tick_all(due+200,entry,due+200,{15:f})
    assert p['stop']==old_stop and p['target']==target
    x.tick_all(due+300,target+side*.0001,due+300,{15:f})
    if not is_tp:assert x.pending['kind']=='exit' and x.pending['reason']=='target'
    else:
     assert x.pending is None and p['tp_trail_peak']==target+side*.0001
     peak=target+side*.3*atr
     x.tick_all(due+400,peak,due+400,{15:f});assert x.pending is None and p['tp_trail_peak']==peak
     x.tick_all(due+500,peak-side*.14*atr,due+500,{15:f});assert x.pending is None
     x.tick_all(due+600,peak-side*.16*atr,due+600,{15:f})
     assert x.pending['kind']=='exit' and x.pending['reason']=='trailing_tp'
     # Subsequent target touch must not cancel an already pending trailing exit.
     pending=x.pending;x.tick_all(due+700,peak,due+700,{15:f});assert x.pending==pending
  f=mkframe(now+900000,2)
  trail.tick_all(now+900000,100,now+900000,{15:f});due=trail.pending['due']
  assert trail.quote_depth(due,[(99.999,50)],[(100.001,50)],due,1)['event']=='entry'
  p=trail.position;trail.tick_all(due+100,p['entry']+.02,due+100,{15:mkframe(due+100,2,False)})
  assert p['stop']>p['initial_stop']
  await a.durable([a.state_op(trail)])
  f=mkframe(now+900000,2)
  bothtp.tick_all(now+900000,100,now+900000,{15:f});due=bothtp.pending['due']
  assert bothtp.quote_depth(due,[(99.999,50)],[(100.001,50)],due,1)['event']=='entry'
  p=bothtp.position;bothtp.tick_all(due+100,p['target']+.02,due+100,{15:mkframe(due+100,2,False)})
  assert p['tp_trail_peak']>p['target'] and bothtp.pending is None
  await a.durable([a.state_op(bothtp)])
 print('PASS 152 pattern/setting fills, symmetric SL/TP trailing and restart')
asyncio.run(check())
