import sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent/'server'))
from adaptive38 import AdaptiveShadow,sweep
with tempfile.TemporaryDirectory() as d:
 p=Path(d)/'state.json'
 s=AdaptiveShadow(p,min_pf=3,min_recommend=3,sl_grid=[.8,1.6],tp_grid=[.16])
 assert not s.allows(1) and s.allows(2)
 assert not s.signal('excluded',1,1,1,1000,100)
 def case(i,pnl):
  t=100000+i*900000
  assert s.signal(str(i),2,1,1,t,100,entry_limit=2)
  s.quote(t+300,t+300,[(99.999,100)],[(100.001,100)])
  x=102 if pnl else 98
  s.quote(t+1000,t+1000,[(x,100)],[(x+.001,100)])
  s.quote(t+1301,t+1301,[(x,100)],[(x+.001,100)])
  assert not s.has_active()
 for i in range(3):case(i,False)
 assert not s.allows(2) and s.report()['patterns']['2']['gate_completed']==3
 for i in range(3,6):case(i,True)
 assert s.allows(2)
 assert s.report()['patterns']['2']['completed']==6
 old=s.report();s.save()
 x=AdaptiveShadow(p,min_pf=3,min_recommend=3,sl_grid=[.8,1.6],tp_grid=[.16])
 assert x.report()==old
 assert x.signal('gap',2,1,1,99999999,100);x.gap()
 assert not x.has_active() and x.report()['patterns']['2']['expired']==1
 # Exact depth duplication guard across unchanged quote levels.
 used={};assert sweep([(100,1)],2,used)==(100,1)
 assert sweep([(100,1)],2,used)==(0,0)
 assert sweep([(100,2)],2,used)==(100,2)
 print('PASS shadow PF pause/recovery, idle gaps, paired grid, persistence, censoring, depth consumption')
from adaptive38 import BASE,key,update
with tempfile.TemporaryDirectory() as d:
 p=Path(d)/'state.json'
 s=AdaptiveShadow(p,min_pf=3,sl_grid=[.8,1.6],tp_grid=[.16])
 c='2';r=s.rows[c];candidate=(.8,.16)
 for i in range(100):
  b=1 if i%2==0 else -.8
  q=1.2 if i%2==0 else -.4
  for x,v in [(BASE,b),(candidate,q)]:update(r['samples'][key(*x)],v,b)
  s._policy(c,{BASE:b,candidate:q},i+1)
  if i<99:assert s.setting(2)==BASE
 assert s.setting(2)==candidate and r['policy']['stage']=='applied'
 assert r['policy']['train_n']==20 and r['policy']['validation_base']['n']==80
 s.dirty=True;s.save()
 t=AdaptiveShadow(p,min_pf=3,sl_grid=[.8,1.6],tp_grid=[.16])
 assert t.setting(2)==candidate and t.setting(3)==BASE
 print('PASS 20 frozen train + 80 independent validation, per-pattern settings persisted')
