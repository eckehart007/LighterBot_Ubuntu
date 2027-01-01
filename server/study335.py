"""Frozen V335 paper trial definitions. Missing or stale market inputs block entries only."""
import os,json,statistics,math
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from hourly_regime import hourly,HOUR,HOST
from urllib.request import urlopen,Request
from urllib.parse import urlencode

ACTIVE=os.environ.get('LIGHTERBOT_V335')=='1'
SPEC=json.loads(Path(__file__).with_name('study335.json').read_text(encoding='utf8'))
TESTS=SPEC['tests'] if ACTIVE else {}
KL_ACTIVE=ACTIVE and os.environ.get('LIGHTERBOT_KL')=='1'
KL_IDS=('v321_r35_m38k','v321_r35_m38l') if KL_ACTIVE else ()
KL_NEW_IDS=KL_IDS+('v321_r35_m38i4','v321_r35_m38j3','v321_r35_m38j4','v321_r35_m38j5','v321_r35_m38j6') if KL_ACTIVE else ()
ORIGINAL_IDS=set(SPEC['controls'])|set(TESTS)
BEST8_ACTIVE=KL_ACTIVE and os.environ.get('LIGHTERBOT_BEST8')=='1'
BEST8_MODE='v321_r35_m38best8'
BEST8_IDS=(BEST8_MODE,) if BEST8_ACTIVE else ()
SL20_ACTIVE=BEST8_ACTIVE and os.environ.get('LIGHTERBOT_SL20')=='1'
SL20_IDS=('v321_r35_m38fixed20','v321_r35_m38trail20','v321_r35_m38fixedtrailtp','v321_r35_m38bothtrail') if SL20_ACTIVE else ()
M21C_ACTIVE=SL20_ACTIVE and os.environ.get('LIGHTERBOT_M21C')=='1'
M21C_MODE='v321_r35_m21c'
M21C_IDS=(M21C_MODE,) if M21C_ACTIVE else ()
M21D_ACTIVE=M21C_ACTIVE and os.environ.get('LIGHTERBOT_M21D')=='1'
M21D_MODE='v321_r35_m21d'
M21D_IDS=(M21D_MODE,) if M21D_ACTIVE else ()
M21RISK_ACTIVE=M21D_ACTIVE and os.environ.get('LIGHTERBOT_M21RISK')=='1'
M21RISK_IDS=('v321_r35_m21a_r05','v321_r35_m21d_r05') if M21RISK_ACTIVE else ()
NEW_IDS=KL_NEW_IDS+BEST8_IDS+SL20_IDS+M21C_IDS+M21D_IDS+M21RISK_IDS
BEST8_MAP={-2:(1.56,.40),-14:(1.57,.30),4:(1.49,.40),-7:(1.14,.40),18:(1.40,.40),13:(1.29,.30),-1:(1.42,.30),-3:(1.60,.16)}
if KL_ACTIVE:
    from copy import deepcopy
    for code,mode in zip(('K','L'),KL_IDS):
        t=deepcopy(TESTS['v321_r35_m38i'])
        t.update(name=f'MAIN 38{code} · adaptive paper · 15m',kind='KL research',ref='v321_r35_m38i',adaptive_kl=code)
        TESTS[mode]=t
    for mode,base,label,n,sl,tp in [
        ('v321_r35_m38i4','v321_r35_m38i','38I4',33,1.6,.16),
        ('v321_r35_m38j3','v321_r35_m38j','38J3',32,1.6,.16),
        ('v321_r35_m38j4','v321_r35_m38j','38J4',32,.8,.16),
        ('v321_r35_m38j5','v321_r35_m38j','38J5',32,.3,.16),
        ('v321_r35_m38j6','v321_r35_m38j','38J6',32,1.4,.4),
    ]:
        t=deepcopy(TESTS[base]);t.update(name=f'MAIN {label} · 15m Close · {n} patterns · SL {sl:g} / TP {tp:g} ATR',kind='KL fixed comparison',ref=base,target_atr=tp)
        leg=t['legs'][0];leg['leg']['patterns'].remove(2);leg['leg']['rr']=tp/sl;leg['mult']=sl
        TESTS[mode]=t

if BEST8_ACTIVE:
    t=deepcopy(TESTS['v321_r35_m38i'])
    t.update(name='MAIN 38 BEST8 · 15m Close · 8 patterns · individual SL/TP ATR',kind='BEST8 fixed paper',ref='v321_r29_m38',pattern_sl_tp={str(c):list(v) for c,v in BEST8_MAP.items()},capital='rolling7')
    t.pop('target_atr',None)
    t['legs'][0]['leg']['patterns']=sorted(BEST8_MAP)
    TESTS[BEST8_MODE]=t

if SL20_ACTIVE:
    for mode,sl,trail,trailtp in zip(SL20_IDS,(1.4,1.5,1.4,1.5),(False,True,False,True),(False,False,True,True)):
        t=deepcopy(TESTS['v321_r35_m38i'])
        label=('TRAIL SL' if trail else 'FIXED SL')+(' + TRAIL TP' if trailtp else '')
        t.update(name=f'MAIN 38 {label} · 15m Close · 38 patterns · SL {sl:g} / TP 0.20 ATR',kind='SL20 paper comparison',ref='v321_r29_m38',target_atr=.20,capital='rolling7',price_trailing_atr=trail,price_trailing_tp_retrace_atr=.15 if trailtp else 0.)
        opt=t['legs'][0];opt['leg']['patterns']=list(range(-17,0))+list(range(1,22));opt['leg']['rr']=.20/sl;opt['mult']=sl;opt['trailing']=False
        if trailtp:t['name']=f'MAIN 38 {label} · 15m · 38 patterns · SL {sl:g} / TP trigger 0.20 retrace 0.15 ATR'
        TESTS[mode]=t

if M21C_ACTIVE:
    t=deepcopy(TESTS['v321_r29_opt21_48728'])
    t.update(name='MAIN 21C OPT #48728 · no 1m Hammer',kind='21C paper comparison',ref='v321_r29_opt21_48728',display_rank=21)
    t.pop('sim',None)
    t['legs'][0]['leg']['patterns'].remove(1)
    TESTS[M21C_MODE]=t

if M21D_ACTIVE:
    t=deepcopy(TESTS['v321_r35_m21a'])
    t.update(name='MAIN 21D · 21A · no ordinary bull/bear patterns · BB allowed',kind='21D paper comparison',ref='v321_r35_m21a',entry_pattern_regimes=['transition','sideways','strong_bullish','strong_bearish'])
    TESTS[M21D_MODE]=t

if M21RISK_ACTIVE:
    for mode,base,label in zip(M21RISK_IDS,('v321_r35_m21a',M21D_MODE),('21A','21D')):
        t=deepcopy(TESTS[base])
        t.update(name=f'MAIN {label} · risk 0.5%',kind='21 risk paper comparison',ref=base,position_risk_pct=.5)
        for opt in t['legs']:opt['risk']=.5
        TESTS[mode]=t

ZONE=ZoneInfo('Europe/Tallinn')
multi={}
adaptive={}
adaptive_error='warming'
def update_minutes(rows):
    if not rows:return
    end=rows[-1][0]+60000
    for tf in (30,45,60):
        width=tf*60000;cut=end//width*width
        if multi.get(tf,{}).get('end')==cut:continue
        n=14 if tf!=60 else 10
        start=cut-(n*tf+1)*60000
        src=[r for r in rows if start<=r[0]<cut]
        if len(src)!=n*tf+1 or any(r[0]!=start+j*60000 for j,r in enumerate(src)):continue
        prev=src[0][4];tr=[]
        for j in range(1,len(src),tf):
            part=src[j:j+tf];hi=max(r[2] for r in part);lo=min(r[3] for r in part)
            tr.append(max(hi,prev)-min(lo,prev));prev=part[-1][4]
        if prev>0:multi[tf]=dict(end=cut,n=n,value=100*sum(tr)/n/prev)
def fetch_adaptive(mid,now):
    end=now//HOUR*HOUR
    rows={}
    for lo,hi in ((end-482*HOUR,end-241*HOUR),(end-241*HOUR,end)):
        q=urlencode(dict(market_id=mid,resolution='1h',start_timestamp=lo//1000,end_timestamp=(hi-1)//1000,count_back=241,set_timestamp_to_end='false',merge_mark_price='false'))
        with urlopen(Request(HOST+'/api/v1/candles?'+q,headers={'User-Agent':'LighterBot-paper/1.3.35'}),timeout=10) as r:data=json.loads(r.read(2**20))
        if data.get('code')!=200 or data.get('r')!='1h':raise ValueError('Hourly history unavailable')
        for x in data['c']:
            t=int(x['t'])
            if not lo<=t<hi:continue
            h,l,c=map(float,(x['h'],x['l'],x['c']))
            if not 0<l<=c<=h or not math.isfinite(h):raise ValueError('Invalid candle')
            if t in rows and rows[t]!=(h,l,c):raise ValueError('Conflicting history')
            rows[t]=(h,l,c)
    return hourly_median(rows,end)
def hourly_median(rows,end):
    tr=[100*(max(rows[t][0],rows[t-HOUR][2])-min(rows[t][1],rows[t-HOUR][2]))/rows[t][2] for t in range(end-481*HOUR,end,HOUR)]
    return dict(end=end,value=tr[-1],median=statistics.median(tr[:-1]))
def ready(now):
    required={x['regime']['tf'] for x in TESTS.values() if x.get('regime') and (x['regime']['tf']!=60 or x['regime']['n']!=14)}
    return {str(tf):multi.get(tf,{}).get('end')==now//(tf*60000)*(tf*60000) for tf in required}|({'adaptive':adaptive.get('end')==now//HOUR*HOUR} if any(x.get('regime',{}).get('adaptive') for x in TESTS.values()) else {})
def pick(engine,now,allowed):
    test=TESTS[engine.mode];f=test.get('regime')
    def leg():
        return next((i for i,x in enumerate(engine.specs) if test.get('session','both') in ('both',x.session) and allowed(x.session,now)),None)
    if not f:return leg()
    if f.get('weekdays') and datetime.fromtimestamp(now/1000,ZONE).weekday()>=5:return None
    h=hourly.snapshot(now)
    if not h['ready']:return None
    hour=h['atr14_pct'];c=h.get('chop14');e=h.get('er14')
    if f.get('cap') is not None and hour>=f['cap']:return None
    tf=f['tf'];a=hour
    if tf!=60 or f['n']!=14:
        v=multi.get(tf,{})
        if v.get('end')!=now//(tf*60000)*(tf*60000) or v['n']!=f['n']:return None
        a=v['value']
    if f.get('adaptive'):
        if adaptive.get('end')!=now//HOUR*HOUR:return None
        high=adaptive['value']>=adaptive['median']
    else:high=a>=f['min']
    trend=high and (f.get('chop') is None or c is not None and c<=f['chop']) and (f.get('er') is None or e is not None and e>=f['er'])
    if f['kind']!='combo':return leg() if trend else None
    if c is None or e is None:return None
    if allowed('outside',now):
        if trend:return 0
        if len(engine.legs)==4 and not high and a>=f['low_min'] and c<=f['low_chop'] and e>=f['low_er']:return 3
    if allowed('usa',now):
        if trend:return 1
        if high and hour<=f['reverse_max'] and c>=f['reverse_chop'] and e<f['er']:return 2
    return None

def protect(e,now,price):
    p=e.position
    if not p or e.pending or not getattr(e,'guard',None):return
    s=p['side']
    if s*(price-p['stop'])<=0:e.promote_exit('paper_atr_stop',now,price)
    elif e.guard=='Trail' and s*(price-p['stop'])>p['guard_distance']:
        p['stop']=price-s*p['guard_distance'];e.stats_dirty=True
def trend_engine(mode,cfg):
    from v319 import LongTrendPaper
    from paper import TrendPaper
    t=TESTS[mode];base=t['trend']
    from trend335 import StudyTrendPaper
    e=LongTrendPaper(base,cfg) if base.startswith('v319_') else StudyTrendPaper(base,cfg,t) if 'cost_floor_pct' in t else TrendPaper(base,cfg)
    e.mode=mode;e.timeframe=t['legs'][0]['leg']['tf'];e.guard=t.get('guard')
    if 'slope_scale' in t:e.slope_scale=t['slope_scale']
    return e

def pattern_report(path,mode,start):
    """Only fills belonging to this account run. Zero loss gives undefined PF."""
    import sqlite3
    from contextlib import closing
    groups={}
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        for (payload,) in db.execute('SELECT payload FROM trades WHERE mode=?',(mode,)):
            t=json.loads(payload)
            if t.get('run_started_ms')!=start:continue
            k=(t.get('pattern','?'),t.get('timeframe'),t.get('side'),t.get('leg'))
            g=groups.setdefault(k,dict(pattern=k[0],tf=k[1],side=k[2],leg=k[3],n=0,wins=0,net=0,gross_profit=0,gross_loss=0,partial=0))
            p=t['pnl'];g['n']+=1;g['net']+=p;g['wins']+=int(p>0)
            g['gross_profit']+=max(p,0);g['gross_loss']+=max(-p,0)
            g['partial']+=int(t.get('fill_fraction',1)<.999999)
    for g in groups.values():
        g.update(wr=100*g['wins']/g['n'],pf=g['gross_profit']/g['gross_loss'] if g['gross_loss'] else None)
    return sorted(groups.values(),key=lambda g:-g['net'])

def scaled_regime(engine,bars):
    """V12.1 seconds.trend on completed 15m bars. A new list is published per close."""
    if len(bars)<107:return 'warming'
    if getattr(engine,'_scaled_bars',None) is bars:return engine._scaled_value
    scale=engine.slope_scale
    def sma(n,lag):
        return sum(b[3] for b in bars[len(bars)-lag-n:len(bars)-lag])/n
    x,y,z=(sma(n,0) for n in (20,50,100))
    d=100*(z/sma(100,5)-1)
    result='neutral'
    if x>y>z and d>=.01*scale:result='bullish'
    if x<y<z and d<=-.01*scale:
        result='bearish'
        if bars[-1][3]<x and 100*(x/sma(20,5)-1)<=-.03*scale and 100*(y/sma(50,5)-1)<=-.02*scale:
            result='strong_bearish'
    engine._scaled_bars=bars
    engine._scaled_value=result
    return result
