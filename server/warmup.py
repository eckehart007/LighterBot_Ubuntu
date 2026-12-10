"""Bounded read-only Lighter candle recovery. Backfill is warmup only, never a fill.
API: https://github.com/elliottech/lighter-python/blob/main/docs/CandlestickApi.md
"""
import json, math, urllib.request
from urllib.parse import urlencode
MINUTE=60000
LIMIT=3915
HOST='https://mainnet.zklighter.elliot.ai'

def missing_ranges(rows,minute,limit=LIMIT):
    seen={r[0] for r in rows};start=minute*MINUTE-limit*MINUTE;end=minute*MINUTE
    missing=[t for t in range(start,end,MINUTE) if t not in seen]
    out=[]
    for t in missing:
        if out and t==out[-1][1]+MINUTE and (t-out[-1][0])//MINUTE<450:out[-1]=(out[-1][0],t)
        else:out.append((t,t))
    return out

def fetch_chunk(mid,start,end):
    # The request uses seconds; response t is the UTC candle start in ms.
    args=dict(market_id=mid,resolution='1m',start_timestamp=start//1000,end_timestamp=(end+MINUTE-1)//1000,count_back=(end-start)//MINUTE+1,set_timestamp_to_end='false',merge_mark_price='false')
    req=urllib.request.Request(HOST+'/api/v1/candles?'+urlencode(args),headers={'User-Agent':'LighterBot-paper-warmup/1.3.19'})
    with urllib.request.urlopen(req,timeout=8) as r:data=json.loads(r.read(2*1024*1024))
    if data.get('code')!=200 or data.get('r') not in ('1m',None):raise ValueError('Unexpected candle API response')
    rows={}
    for x in data.get('c',[]):
        t=int(x['t']);v=tuple(float(x[k]) for k in ('o','h','l','c'))
        if t%MINUTE or not start<=t<=end:continue
        o,h,l,c=v
        if not all(math.isfinite(a) and a>0 for a in v) or not l<=min(o,c)<=max(o,c)<=h:raise ValueError('Invalid candle OHLC')
        rows[t]=(t,*v)
    return list(rows.values())

def recover(mid,rows,minute,fetch=fetch_chunk):
    result=[]
    # Most recent missing ranges first; no more than 9 requests per pass.
    for lo,hi in reversed(missing_ranges(rows,minute)[-9:]):result.extend(fetch(mid,lo,hi))
    return result

def merge(rows,recovered,minute):
    # Preserve captured candles when the exchange history overlaps.
    lo=(minute-LIMIT)*MINUTE;hi=minute*MINUTE
    d={r[0]:r for r in recovered if lo<=r[0]<hi};d.update({r[0]:r for r in rows if lo<=r[0]<hi})
    return [d[t] for t in sorted(d)]
