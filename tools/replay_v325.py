import sys,sqlite3,json,datetime,functools,argparse
from pathlib import Path
parser=argparse.ArgumentParser(description='Offline V325 MAIN16–22 replay; approximate depth, retained closed bars across gaps. Use a DB backup on disk, never live DB or /tmp.')
parser.add_argument('database',type=Path);parser.add_argument('hourly_json',type=Path);parser.add_argument('output',type=Path)
args=parser.parse_args()
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
import v321
from paper import Settings
from research import CandleFrame
from hourly_regime import values,hourly,HOUR
from zoneinfo import ZoneInfo
orig=v321.allowed
@functools.lru_cache(maxsize=32)
def allowed_cached(s,m):return orig(s,m*60000)
v321.allowed=lambda s,t:allowed_cached(s,t//60000)
con=sqlite3.connect(args.database.resolve().as_uri()+'?mode=ro',uri=True)
quotes=list(con.execute('select ts,bid,ask from quotes order by ts'))
candles={t//60000:[o,h,l,cl] for t,o,h,l,cl in con.execute('select * from candles order by ts')}
zone=ZoneInfo('Europe/Tallinn')
def day(t):return datetime.datetime.fromtimestamp(t/1000,zone).strftime('%d.%m')
api=json.loads(args.hourly_json.read_text())
hours={}
for t in range(quotes[0][0]//HOUR*HOUR,quotes[-1][0]//HOUR*HOUR+HOUR,HOUR):
 try:hours[t]=values(api,t)
 except ValueError:hours[t]=None
print('Source',len(quotes),len(candles),'hourly ready',sum(x is not None for x in hours.values()),'of',len(hours),flush=True)
ps=[v321.make(m,Settings(extra_slip_pct=.01)) for m in v321.MAIN_MODES[15:22]]
for p in ps:p.configure_capital('rolling7');p.start()
fs={tf:CandleFrame(tf) for tf in (1,2,3,5,15)}
rec=[[] for p in ps];daily=[{} for p in ps];last=None;d=None;prev=None;oldhour=None
for ts,bid,ask in quotes:
 if not 0<bid<=ask:continue
 m=ts//60000;price=(bid+ask)/2;hour=ts//HOUR*HOUR
 if hour!=oldhour:hourly.current=hours[hour];oldhour=hour
 if m!=last:
  nd=day(ts)
  if d is not None and d!=nd:
   for i,p in enumerate(ps):daily[i][d]=p.equity(*prev)
  d=nd
  gap=last is not None and (m>last+1 or (m-1) not in candles)
  if gap:
   for p in ps:p.gap()
  for tf,f in fs.items():
   f.closed=None;f.bucket=m//tf
   # Retain previously completed bars across gaps, as in previous permissive research.
   # Live reconnect can reset and REST backfill; that timing is not reproduced here.
   if last is not None and m%tf==0:
    g=[candles.get(k) for k in range(m-tf,m)]
    if all(x is not None for x in g) and m==last+1:
     b=[g[0][0],max(x[1] for x in g),min(x[2] for x in g),g[-1][3]];f.closed=((m-tf)*60000,*b);f.bars=(f.bars+[b])[-260:];f.cache={}
  for p in ps:p.advance_capital(ts)
  last=m
 closed=any(f.closed is not None for f in fs.values())
 for i,p in enumerate(ps):
  if closed or p.position or p.pending or p.watch:p.tick_all(ts,price,ts,fs)
  if p.position or p.pending:
   e=p.quote_depth(ts,[(bid,100.)],[(ask,100.)],ts,ts)
   if e and e['event']=='exit':rec[i].append(e['trade'])
 for f in fs.values():f.closed=None
 prev=(bid,ask)
out=[]
for i,p in enumerate(ps):
 daily[i][d]=p.equity(*prev);r=rec[i];s={};prior=1100
 for dd,v in daily[i].items():s[dd]=v-prior;prior=v
 assert len(r)==p.trades
 out.append(dict(mode=p.mode,eq=p.equity(*prev),balance=p.balance,peak=p.peak,dd=p.dd*100,n=p.trades,wins=p.wins,pf=p.gp/p.gl if p.gl else None,open=bool(p.position),daily=s,stats=p.session_stats,allocation=p.entry_capital(),reserve=p.balance-p.entry_capital()))
args.output.write_text(json.dumps(out,indent=2));print(json.dumps(out,indent=2),flush=True)
