import os,sys,subprocess,tempfile
from pathlib import Path
if len(sys.argv)==1:
 with tempfile.TemporaryDirectory(prefix='paper335-m21risk-check-') as d:
  env=dict(os.environ,LIGHTERBOT_DATA=d,LIGHTERBOT_OFFLINE='1',LIGHTERBOT_V335='1',LIGHTERBOT_KL='1',LIGHTERBOT_BEST8='1',LIGHTERBOT_SL20='1',LIGHTERBOT_M21C='1',LIGHTERBOT_M21D='1',LIGHTERBOT_LEGACY_TEST='0',NUMBA_DISABLE_JIT='1')
  env.pop('LIGHTERBOT_M21RISK',None)
  for phase in ('old','add','restore'):
   if phase!='old':env['LIGHTERBOT_M21RISK']='1'
   subprocess.run([sys.executable,__file__,phase],env=env,check=True)
 print('PASS 76→78 additive migration, original starts and 0.5% controls persist')
 sys.exit()
sys.path.insert(0,str(Path(__file__).parent/'server'))
import asyncio,app as a,study335 as s
from copy import deepcopy
from depth import entry_sweep
from datetime import datetime,timezone
async def check():
 async with a.lifespan(a.app):
  now=1798404000000//3600000*3600000;a.nowms=lambda:now
  orig=a.engines['v321_r35_m21a'];d=a.engines[s.M21D_MODE]
  if sys.argv[1]=='old':
   assert len(a.engines)==76
   for e in (orig,d):
    e.balance=1042.25;e.trades=3;e.run_started_ms=now-86400000;e.start();e.capital_plan.settle(e.balance)
    await a.durable([a.state_op(e)])
   return
  assert len(a.engines)==78
  for e in (orig,d):assert e.enabled and e.balance==1042.25 and e.trades==3 and e.run_started_ms==now-86400000
  es=[a.engines[m] for m in s.M21RISK_IDS]
  for e,o in zip(es,(orig,d)):
   old=deepcopy(s.TESTS[o.mode]);new=deepcopy(s.TESTS[e.mode])
   for k in ('name','kind','ref','position_risk_pct'):old.pop(k,None);new.pop(k,None)
   for opt in new['legs']:assert opt.pop('risk')==.5
   assert new==old and e.capital_plan.mode=='rolling7'
   for x,y in zip(e.legs,o.legs):
    assert x.cfg.risk_pct==.5 and y.cfg.risk_pct==2 and x.experiment==y.experiment and x.stop_scale==y.stop_scale
    for side in (-1,1):
     for sd in (.01,.5,2.):
      fill=100.;stop=fill-side*sd;w,q,v,_,_=entry_sweep([(fill,100.)],side,1000,stop,x.cfg,risk_scale=x.stop_scale)
      _,q2,_,_,_=entry_sweep([(fill,100.)],side,1000,stop,y.cfg,risk_scale=y.stop_scale)
      sl,tp=x.levels(fill,{'side':side,'stop':stop});assert (sl,tp)==y.levels(fill,{'side':side,'stop':stop})
      assert q<=q2+1e-8 and q*abs(fill-sl)<=5+1e-8 and v<=1000+1e-8
      if sd==.01:assert abs(q-q2)<1e-8
      if sd==2.:assert abs(q*abs(fill-sl)-5)<1e-8
   assert a.account_state(e)['position_risk_pct']==.5
  if sys.argv[1]=='restore':
   assert all(e.enabled and e.run_started_ms==now for e in es);return
  assert all(not e.enabled for e in es)
  try:await a.control_group('study335m21risk','start')
  except a.HTTPException as x:assert x.status_code==409
  else:raise AssertionError('Started on stale data')
  for m in (a.market,a.depth_market):m.update(connected=True,quote_ms=now)
  a.hourly.current=dict(end_ms=now,atr14_pct=1.1,chop14=35,er14=.4)
  src=[(now-i*60000,100,101,99,100) for i in range(3915,0,-1)]
  for f in a.frames.values():f.seed(src,now)
  old={m:(x.enabled,x.run_started_ms,x.trades) for m,x in a.engines.items() if m not in s.M21RISK_IDS}
  assert set((await a.control_group('study335m21risk','start'))['changed'])==set(s.M21RISK_IDS)
  assert {m:(x.enabled,x.run_started_ms,x.trades) for m,x in a.engines.items() if m not in s.M21RISK_IDS}==old
  assert not (await a.control_group('study335m21risk','start'))['changed']
  t=int(datetime(2026,12,27,15,tzinfo=timezone.utc).timestamp()*1000)
  a.hourly.current=dict(end_ms=t//3600000*3600000,atr14_pct=1.1,chop14=35,er14=.4)
  for r in ('transition','sideways','strong_bullish','strong_bearish','bullish','bearish','unknown'):
   for e in (orig,d,*es):a.set_regime(e,{'1m_ma':dict(regime=r,asof_ms=t)})
   assert es[0].entry_leg(t)==orig.entry_leg(t)==0 and es[1].entry_leg(t)==d.entry_leg(t)==(0 if r not in ('bullish','bearish','unknown') else None)
 print('PASS all 4 legs exact clone sizing, mirrored LONG/SHORT, tight stop unchanged, wide stop 5 USDC capped, 21D regime retained')
asyncio.run(check())
