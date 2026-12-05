import asyncio, csv, json, os, sqlite3, time, urllib.request, math
from datetime import datetime, timedelta, timezone
from contextlib import asynccontextmanager
from pathlib import Path
import numpy as np
import websockets
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from paper import Paper, Settings
from strategy import load_csv, aggregate, patterns, backtest

ROOT=Path(os.environ.get('LIGHTERBOT_DATA',Path(__file__).resolve().parents[1]/'data')).resolve(); ROOT.mkdir(parents=True,exist_ok=True)
DATASET_ROOT = (Path(__file__).resolve().parents[1] / 'data').resolve()
DB=sqlite3.connect(ROOT/'lighterbot.sqlite3',check_same_thread=False); DB.execute('PRAGMA journal_mode=WAL')
DB.executescript('''CREATE TABLE IF NOT EXISTS state(mode TEXT PRIMARY KEY, payload TEXT NOT NULL); CREATE TABLE IF NOT EXISTS trades(id INTEGER PRIMARY KEY, mode TEXT, payload TEXT); CREATE TABLE IF NOT EXISTS candles(ts INTEGER PRIMARY KEY,o REAL,h REAL,l REAL,c REAL); CREATE TABLE IF NOT EXISTS quotes(ts INTEGER PRIMARY KEY,bid REAL,ask REAL); CREATE TABLE IF NOT EXISTS config(id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT);''')
row=DB.execute('SELECT payload FROM config WHERE id=1').fetchone(); cfg=Settings(**json.loads(row[0])) if row else Settings()
engines={m:Paper(m,cfg) for m in ['profit','always']}
for m,e in engines.items():
    row=DB.execute('SELECT payload FROM state WHERE mode=?',(m,)).fetchone()
    if row:
        d=json.loads(row[0]); e.balance=d['balance']; e.position=d['position']; e.trades=d['trades']; e.wins=d['wins']; e.gp=d['gp']; e.gl=d['gl']; e.dd=d['drawdown_pct']/100; e.peak=d['peak']; e.rejected=d['rejected']; e.pending=d.get('pending') if d.get('pending',{} ) and d['pending']['kind']=='exit' else None
        if e.pending: e.pending['due']=0 # a fresh quote is required after restart
market={'connected':False,'symbol':'BTC','bid':None,'ask':None,'quote_ms':0,'last':None,'error':'Connecting','market_id':None}; last_sample=0
HOST='https://mainnet.zklighter.elliot.ai'; WS='wss://mainnet.zklighter.elliot.ai/stream?readonly=true'
def nowms(): return time.time_ns()//1000000
def persist(e,trade=None):
    with DB:
        if trade: DB.execute('INSERT INTO trades(mode,payload) VALUES(?,?)',(e.mode,json.dumps(trade)))
        DB.execute('INSERT OR REPLACE INTO state VALUES(?,?)',(e.mode,json.dumps(e.state())))
def discover():
    with urllib.request.urlopen(HOST+'/api/v1/orderBooks',timeout=10) as r: j=json.load(r)
    books=j.get('order_books',[])
    found=[x for x in books if x.get('symbol') in ('BTC','BTC-PERP') and x.get('market_type','perp') in ('perp','perpetual')]
    if len(found)!=1: raise RuntimeError('Cannot uniquely discover BTC perpetual market')
    return int(found[0]['market_id'])
async def feed():
    global last_sample
    while True:
        try:
            mid=await asyncio.to_thread(discover); market['market_id']=mid
            async with websockets.connect(WS,ping_interval=20,ping_timeout=20,open_timeout=10,max_size=8*1024*1024) as ws:
                for channel in ('ticker','trade'): await ws.send(json.dumps({'type':'subscribe','channel':f'{channel}/{mid}'}))
                market.update(connected=True,error='',bid=None,ask=None,quote_ms=0)
                seen=set(); last_trade=(-1,-1)
                while True:
                    msg=json.loads(await asyncio.wait_for(ws.recv(),timeout=30)); now=nowms(); typ=msg.get('type','')
                    if typ=='ping': await ws.send('{"type":"pong"}'); continue
                    if msg.get('channel')==f'ticker:{mid}' and 'ticker' in msg:
                        t=msg['ticker']; bid=float(t['b']['price']); ask=float(t['a']['price']); bs=float(t['b']['size']); az=float(t['a']['size']); qt=int(msg.get('timestamp',0))
                        if not (all(math.isfinite(v) for v in [bid,ask,bs,az]) and 0<bid<=ask and bs>=0 and az>=0 and 0<=now-qt<=cfg.max_quote_age_ms): continue
                        market.update(bid=bid,ask=ask,quote_ms=qt,spread_pct=100*(ask-bid)/((ask+bid)/2))
                        if now-last_sample>=1000:
                            with DB: DB.execute('INSERT OR REPLACE INTO quotes VALUES(?,?,?)',(now,bid,ask))
                            last_sample=now
                        for e in engines.values():
                            event=e.quote(now,bid,ask,bs,az,qt)
                            if event: persist(e,event.get('trade'))
                    elif typ=='update/trade' and msg.get('channel')==f'trade:{mid}':
                        for t in sorted(msg.get('trades',[])+msg.get('liquidation_trades',[]),key=lambda t:(int(t['timestamp']),int(t['trade_id']))):
                            tid=int(t['trade_id']); ts=int(t['timestamp']); p=float(t['price'])
                            if tid in seen or (ts,tid)<=last_trade or not math.isfinite(p) or p<=0: continue
                            seen.add(tid); last_trade=(ts,tid)
                            if len(seen)>20000: seen={tid}
                            if abs(now-ts)>10000: continue
                            market['last']=p
                            for e in engines.values():
                                before=(e.position.copy() if e.position else None,e.pending)
                                closed=e.tick(ts,p,now)
                                if closed and e.mode=='profit':
                                    with DB: DB.execute('INSERT OR REPLACE INTO candles VALUES(?,?,?,?,?)',closed)
                                if before!=(e.position,e.pending): persist(e)
        except asyncio.CancelledError: raise
        except Exception as exc:
            market.update(connected=False,error=str(exc),bid=None,ask=None,quote_ms=0)
            for e in engines.values(): e.gap(); persist(e)
            await asyncio.sleep(5)
@asynccontextmanager
async def lifespan(app):
    task=asyncio.create_task(feed()) if os.environ.get('LIGHTERBOT_OFFLINE')!='1' else None
    try: yield
    finally:
        if task:
            task.cancel(); await asyncio.gather(task,return_exceptions=True)
        for e in engines.values(): persist(e)
app=FastAPI(title='LighterBot V1 — PAPER ONLY',lifespan=lifespan)
@app.get('/status')
async def status():
    return {'version':'1.0','paper_only':True,'market':dict(market,stale=nowms()-market['quote_ms']>cfg.max_quote_age_ms),'accounts':[e.state(market['bid'],market['ask']) for e in engines.values()]}
@app.get('/settings')
async def settings(): return vars(cfg)
class Config(BaseModel):
    capital:float=Field(1000,gt=0,le=1e7); risk_pct:float=Field(2,gt=0,le=100); buffer_pct:float=Field(.1,ge=0,lt=10); rr:float=Field(7,gt=0,le=100); extra_slip_pct:float=Field(0,ge=0,lt=10); fee_pct:float=Field(0,ge=0,lt=10); latency_ms:int=Field(300,ge=0,le=60000); max_quote_age_ms:int=Field(2000,gt=0,le=60000)
@app.post('/settings')
async def change(c:Config):
    global cfg
    if any(e.enabled or e.position or e.pending or e.trades for e in engines.values()): raise HTTPException(409,'Stop and reset both accounts before changing settings.')
    cfg=Settings(**c.model_dump());
    with DB: DB.execute('INSERT OR REPLACE INTO config VALUES(1,?)',(json.dumps(vars(cfg)),))
    for m in engines: engines[m]=Paper(m,cfg); persist(engines[m])
    return vars(cfg)
@app.post('/paper/{mode}/{action}')
async def control(mode:str,action:str):
    if mode not in engines: raise HTTPException(404,'Unknown mode')
    e=engines[mode]
    if action=='start': e.start()
    elif action=='stop': e.stop()
    elif action=='close':
        e.stop()
        if e.position and not e.pending: e.pending={'kind':'exit','due':nowms()+cfg.latency_ms,'reason':'manual','signal_ms':nowms(),'signal_price':market['last'] or e.position['entry']}
    elif action=='reset':
        if e.enabled or e.position or e.pending: raise HTTPException(409,'Stop and close position before reset')
        with DB: DB.execute('DELETE FROM trades WHERE mode=?',(mode,))
        engines[mode]=e=Paper(mode,cfg)
    else: raise HTTPException(404,'Unknown action')
    persist(e); return e.state()
@app.get('/trades')
async def trades(): return [json.loads(x[0]) for x in DB.execute('SELECT payload FROM trades ORDER BY id DESC LIMIT 1000')]
@app.get('/market')
async def data(): return {'market':market,'candles':DB.execute('SELECT * FROM candles ORDER BY ts DESC LIMIT 300').fetchall(),'quotes':DB.execute('SELECT * FROM quotes ORDER BY ts DESC LIMIT 300').fetchall()}
# Virtual datasets: the existing Windows client can submit these names as usual.
MULTIYEAR = {f'BTCUSD_bitstamp_1min_{n}years.csv': tuple(range(2026-n, 2026))
             for n in (3, 5, 10)}

def annual_path(year):
    return DATASET_ROOT / f'BTCUSD_bitstamp_1min_{year}.csv'

def safe_dataset(path):
    path = path.resolve()
    return path.parent == DATASET_ROOT and path.suffix == '.csv' and path.is_file()

ALL_HISTORY = 'BTCUSD_bitstamp_1min_all_history.csv'

def available_years():
    prefix = 'BTCUSD_bitstamp_1min_'
    return tuple(sorted(int(p.stem[len(prefix):]) for p in DATASET_ROOT.glob(prefix+'[0-9][0-9][0-9][0-9].csv') if safe_dataset(p)))

def endpoint(path, last=False):
    with path.open('rb') as f:
        if last:
            f.seek(0, 2)
            f.seek(max(0,f.tell()-8192))
            line = f.read().splitlines()[-1]
        else:
            f.readline()
            line = f.readline()
    return datetime.fromisoformat(line.decode('utf-8-sig').split(',')[0].replace('Z','+00:00'))

def list_datasets():
    names = {p.name for p in DATASET_ROOT.glob('*.csv') if safe_dataset(p)}
    names.update(name for name, years in MULTIYEAR.items()
                 if all(safe_dataset(annual_path(y)) for y in years))
    years = available_years()
    if years and years == tuple(range(years[0],years[-1]+1)):
        names.add(ALL_HISTORY)
    return sorted(names)

def load_dataset(name):
    if name not in MULTIYEAR and name != ALL_HISTORY:
        path = (DATASET_ROOT / name).resolve()
        if not safe_dataset(path):
            raise ValueError('Dataset not found in server data directory')
        a, first, last = load_csv(path)
        return a, first, last, None

    is_all = name == ALL_HISTORY
    years = available_years() if is_all else MULTIYEAR[name]
    if not years or years != tuple(range(years[0],years[-1]+1)):
        raise ValueError('Annual datasets are missing or non-contiguous')
    step = timedelta(minutes=1)
    first = endpoint(annual_path(years[0])) if is_all else datetime(years[0], 1, 1, tzinfo=timezone.utc)
    end = endpoint(annual_path(years[-1]), last=True)+step if is_all else datetime(years[-1]+1, 1, 1, tzinfo=timezone.utc)
    count = (end-first)//step
    # Allocate OHLC once, without a list of millions of Python tuples.
    a = np.empty((count, 4), dtype=np.float64)
    index = 0
    expected = first
    for year in years:
        path = annual_path(year)
        if not safe_dataset(path):
            raise ValueError(f'Missing annual dataset: {path.name}')
        year_end = end if year == years[-1] else datetime(year+1, 1, 1, tzinfo=timezone.utc)
        with path.open(newline='', encoding='utf-8-sig') as f:
            reader = csv.reader(f)
            header = next(reader, [])
            try:
                columns = [header.index(k) for k in ('datetime_utc','open','high','low','close')]
            except ValueError as exc:
                raise ValueError(f'Invalid CSV header: {path.name}') from exc
            for row in reader:
                try:
                    t = datetime.fromisoformat(row[columns[0]].replace('Z','+00:00'))
                    o,h,l,c = (float(row[k]) for k in columns[1:])
                except (ValueError, IndexError) as exc:
                    raise ValueError(f'Invalid row in {path.name}, line {reader.line_num}') from exc
                if t != expected or t >= year_end or index >= count:
                    raise ValueError(f'Non-contiguous or unexpected minute in {path.name}: expected {expected}, got {t}')
                if not all(math.isfinite(x) and x>0 for x in (o,h,l,c)) or h<max(o,c) or l>min(o,c) or l>h:
                    raise ValueError(f'Invalid OHLC in {path.name} at {t}')
                a[index] = (o,h,l,c)
                index += 1
                expected += step
        if expected != year_end:
            raise ValueError(f'Incomplete annual dataset: {path.name}, expected through {year_end-step}')
    if index != count:
        raise ValueError('Incorrect multi-year row count')
    return a, first, end-step, None if is_all else len(years)

@app.get('/datasets')
async def datasets(): return list_datasets()
class BacktestRequest(BaseModel):
    dataset:str='BTCUSD_bitstamp_1min_2025.csv'; timeframe:int=1; cost_pct:float=Field(.01,ge=0,lt=10); mode:str='both'; delay_entry:bool=False; legacy_fills:bool=False
lock=asyncio.Lock()
def run_test(req,settings):
    tf=req.timeframe
    if tf<1 or 60%tf or req.mode not in ('both','profit','always','off'): raise ValueError('Invalid timeframe or mode')
    a,first,last,period_years=load_dataset(req.dataset)
    offset = (-first.minute)%tf
    if req.dataset != ALL_HISTORY and offset: raise ValueError('Misaligned data')
    if len(a)-offset<tf*3: raise ValueError('Insufficient data')
    first += timedelta(minutes=offset)
    a=a[offset:offset+(len(a)-offset)//tf*tf]; last=first+timedelta(minutes=len(a)-1)
    b=a if tf==1 else aggregate(a,tf); sig,lo,hi=patterns(b); out=[]
    years = period_years or (len(a)/1440/365.2425)
    for m in (['profit','always'] if req.mode=='both' else [req.mode]):
        r=backtest(a,b,sig,lo,hi,tf,{'off':0,'profit':1,'always':2}[m],req.cost_pct/200,req.cost_pct/200,settings.fee_pct/100,settings.capital,settings.risk_pct/100,settings.buffer_pct/100,settings.rr,1,req.delay_entry,req.legacy_fills)
        out.append(dict(mode=m,**{k:float(v) if math.isfinite(v) else None for k,v in zip('equity return_pct drawdown_pct trades win_pct profit_factor avg_hold_min signals'.split(),r)}))
        equity = out[-1]['equity']
        cagr = 100 * math.expm1(math.log(equity/settings.capital)/years) if equity is not None and equity > 0 else (-100.0 if equity is not None else None)
        out[-1]['cagr_pct'] = cagr if cagr is not None and math.isfinite(cagr) else None
    return {'dataset':req.dataset,'bars':len(a),'first':str(first),'last':str(last),'period_years':years,'model':'OHLC research; not actual fills; no funding','request':req.model_dump(),'results':out}
@app.post('/backtest')
async def test(req:BacktestRequest):
    if lock.locked(): raise HTTPException(409,'Backtest already running')
    async with lock:
        try: return await asyncio.to_thread(run_test,req,cfg)
        except ValueError as exc: raise HTTPException(400,str(exc))
