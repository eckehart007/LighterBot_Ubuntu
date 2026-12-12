"""Exchange OHLC only; 15 contiguous completed UTC hours; same SMA TR14 as replay."""
import math,json,urllib.request
from urllib.parse import urlencode
HOUR=3600000
HOST='https://mainnet.zklighter.elliot.ai'

def values(payload,now):
    if payload.get('code')!=200 or payload.get('r')!='1h':raise ValueError('Unexpected hourly candle response')
    end=now//HOUR*HOUR
    rows={}
    for x in payload.get('c',[]):
        t=int(x['t'])
        if t<end-15*HOUR or t>=end:continue
        o,h,l,c=(float(x[k]) for k in ('o','h','l','c'))
        if t%HOUR or not all(math.isfinite(v) and v>0 for v in (o,h,l,c)) or not l<=min(o,c)<=max(o,c)<=h:raise ValueError('Invalid hourly OHLC')
        row=(o,h,l,c)
        if t in rows and rows[t]!=row:raise ValueError('Conflicting hourly candles')
        rows[t]=row
    keys=range(end-15*HOUR,end,HOUR)
    if any(t not in rows for t in keys):raise ValueError('Missing completed hourly candles')
    b=[rows[t] for t in keys];c=[x[3] for x in b]
    tr=sum(max(b[i][1]-b[i][2],abs(b[i][1]-c[i-1]),abs(b[i][2]-c[i-1])) for i in range(1,15))
    span=max(x[1] for x in b[1:])-min(x[2] for x in b[1:]);steps=sum(abs(c[i]-c[i-1]) for i in range(1,15))
    return dict(end_ms=end,atr14_pct=100*tr/14/c[-1],chop14=100*math.log10(tr/span)/math.log10(14) if span>0 and tr>0 else None,er14=abs(c[-1]-c[0])/steps if steps>0 else 0.)

def fetch(mid,now):
    end=now//HOUR*HOUR
    args=dict(market_id=mid,resolution='1h',start_timestamp=(end-20*HOUR)//1000,end_timestamp=(end-1)//1000,count_back=20,set_timestamp_to_end='false',merge_mark_price='false')
    req=urllib.request.Request(HOST+'/api/v1/candles?'+urlencode(args),headers={'User-Agent':'LighterBot-paper/1.3.22'})
    with urllib.request.urlopen(req,timeout=8) as r:data=json.loads(r.read(1024*1024))
    return values(data,now)

class HourlyRegime:
    def __init__(self):self.current=None;self.error='waiting for exchange OHLC'
    def snapshot(self,now):
        ready=self.current is not None and self.current['end_ms']==now//HOUR*HOUR
        return dict(self.current or {},ready=ready,error=None if ready else self.error)
    def allows(self,thresholds,now):
        s=self.snapshot(now)
        if not s['ready']:return False
        a,c,e=thresholds
        return s['atr14_pct']>=a and (c is None or s['chop14'] is not None and s['chop14']<=c) and (e is None or s['er14']>=e)

hourly=HourlyRegime()
