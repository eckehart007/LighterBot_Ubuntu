"""Offline-only 69→70 migration, fixed BEST8 all signal codes and restart."""
import os,sys,subprocess,tempfile
from pathlib import Path
if len(sys.argv)==1:
 with tempfile.TemporaryDirectory(prefix='paper335-best8-check-') as d:
  env=dict(os.environ,LIGHTERBOT_DATA=d,LIGHTERBOT_OFFLINE='1',LIGHTERBOT_V335='1',LIGHTERBOT_KL='1',LIGHTERBOT_LEGACY_TEST='0',NUMBA_DISABLE_JIT='1')
  env.pop('LIGHTERBOT_BEST8',None)
  subprocess.run([sys.executable,__file__,'old'],env=env,check=True)
  env['LIGHTERBOT_BEST8']='1'
  subprocess.run([sys.executable,__file__,'add'],env=env,check=True)
  subprocess.run([sys.executable,__file__,'restore'],env=env,check=True)
 print('PASS 69→70 additive migration, independent start and restart, all 38 pattern gates')
 sys.exit()
sys.path.insert(0,str(Path(__file__).parent/'server'))
import asyncio,app as a,study335 as s
from types import SimpleNamespace
async def check():
 async with a.lifespan(a.app):
  now=1798404000000//3600000*3600000
  a.nowms=lambda:now
  orig=a.engines['v321_r29_m38'];kl=a.engines['v321_r35_m38l']
  if sys.argv[1]=='old':
   assert len(a.engines)==69
   for e in (orig,kl):
    e.balance=1042.25;e.trades=3;e.run_started_ms=now-86400000;e.start()
    await a.durable([a.state_op(e)])
   return
  assert len(a.engines)==70 and len(s.KL_NEW_IDS)==7 and len(s.BEST8_IDS)==1
  for e in (orig,kl):
   assert e.enabled and e.balance==1042.25 and e.trades==3 and e.run_started_ms==now-86400000
  e=a.engines[s.BEST8_MODE]
  assert e.legs[0].pattern_filter.keys()==s.BEST8_MAP.keys()
  assert not e.legs[0].experiment['trailing'] and e.legs[0].experiment['atr_period']==10
  assert e.capital_plan is not None
  if sys.argv[1]=='restore':
   assert e.enabled and e.run_started_ms==now
   return
  assert not e.enabled
  try:await a.control_group('study335best8','start')
  except a.HTTPException as x:assert x.status_code==409
  else:raise AssertionError('Started on stale data')
  for m in (a.market,a.depth_market):m.update(connected=True,quote_ms=now)
  a.hourly.current=dict(end_ms=now,atr14_pct=1.1,chop14=35,er14=.4)
  src=[(now-i*60000,100,101,99,100) for i in range(3915,0,-1)]
  for f in a.frames.values():f.seed(src,now)
  old={m:x.enabled for m,x in a.engines.items() if m!=s.BEST8_MODE}
  r=await a.control_group('study335best8','start');assert r['changed']==[s.BEST8_MODE]
  assert {m:x.enabled for m,x in a.engines.items() if m!=s.BEST8_MODE}==old
  assert (await a.control_group('study335best8','start'))['changed']==[]
  # Fixtures use an independent fresh account per code; production group state untouched.
  from strategy import EXTENDED_NAMES
  from research import wilder
  for i,code in enumerate(sorted(EXTENDED_NAMES)):
   if code==0:continue
   x=a.make_engine(s.BEST8_MODE);x.start()
   t=now+(i+1)*900000
   bar=[100,100.1,99.9,100]
   frame=SimpleNamespace(bars=[bar]*260,closed=(t-900000,*bar),bucket=t//900000,bar=bar,cache={},atr=lambda n:.2,detector=lambda extended:(code,99.9,100.1))
   x.tick_all(t,100,t,{15:frame})
   if code not in s.BEST8_MAP:
    assert x.pending is None,(code,x.pending)
    continue
   assert x.pending is not None,code
   sl,tp=s.BEST8_MAP[code];atr=wilder(frame.bars[-100:],10)
   assert abs(x.pending['kl_sl_mult']-sl)<1e-12 and abs(x.pending['kl_tp_mult']-tp)<1e-12
   due=x.pending['due'];ev=x.quote_depth(due,[(99.999,50)],[(100.001,50)],due,1)
   assert ev['event']=='entry',(code,ev)
   pos=x.position;side=1 if code>0 else -1
   assert abs(side*(pos['entry']-pos['stop'])-sl*atr)<1e-8
   assert abs(side*(pos['target']-pos['entry'])-tp*atr)<1e-8
  print('PASS BEST8 8 exact fixed ATR settings and rejected remaining patterns')
asyncio.run(check())
