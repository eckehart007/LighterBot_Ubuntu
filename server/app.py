import asyncio, csv, json, os, sqlite3, time, urllib.request, math
from datetime import datetime, timedelta, timezone
from contextlib import asynccontextmanager, closing
from collections import deque
from copy import deepcopy
from fastapi.responses import JSONResponse
from storage import StorageWriter, StorageError
from pathlib import Path
import numpy as np
import websockets
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field
from paper import Paper, Settings, CLOSE_PATTERN_DEPTH, EXTENDED_MODES, ALL_BREAKOUT_DEPTH, ALL_CLOSE_DEPTH, ALL_CLOSE_MICRO_DEPTH, LADDER_MODES
from depth import DepthPaper, OrderBook, ENTRY_SLIP_PCT, MIN_FILL
from strategy import load_csv, aggregate, patterns, extended_patterns, backtest, backtest_tr, TR_TARGET_FRACTION, MICRO_TARGET_FRACTION

ROOT=Path(os.environ.get('LIGHTERBOT_DATA',Path(__file__).resolve().parents[1]/'data')).resolve(); ROOT.mkdir(parents=True,exist_ok=True)
DATASET_ROOT = (Path(__file__).resolve().parents[1] / 'data').resolve()
DB_PATH=ROOT/'lighterbot.sqlite3'
DB=sqlite3.connect(DB_PATH); DB.execute('PRAGMA journal_mode=WAL')
DB.executescript('''CREATE TABLE IF NOT EXISTS state(mode TEXT PRIMARY KEY, payload TEXT NOT NULL); CREATE TABLE IF NOT EXISTS trades(id INTEGER PRIMARY KEY, mode TEXT, payload TEXT); CREATE TABLE IF NOT EXISTS candles(ts INTEGER PRIMARY KEY,o REAL,h REAL,l REAL,c REAL); CREATE TABLE IF NOT EXISTS quotes(ts INTEGER PRIMARY KEY,bid REAL,ask REAL); CREATE TABLE IF NOT EXISTS config(id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT);''')
DB.executescript('''CREATE TABLE IF NOT EXISTS rejected_trades(id INTEGER PRIMARY KEY, mode TEXT NOT NULL, ts INTEGER NOT NULL, payload TEXT NOT NULL); CREATE INDEX IF NOT EXISTS rejected_mode_id ON rejected_trades(mode,id);''')
with DB:
    DB.execute("CREATE TABLE IF NOT EXISTS settings_migrations (name TEXT PRIMARY KEY)")
    first_upgrade = DB.execute("INSERT OR IGNORE INTO settings_migrations VALUES (?)",
                               ("drawdown_default_10",)).rowcount
    if first_upgrade:
        saved = DB.execute("SELECT payload FROM config WHERE id=1").fetchone()
        if saved:
            settings = json.loads(saved[0])
            if settings.get("max_drawdown_pct") == 5:
                settings["max_drawdown_pct"] = 10.0
                DB.execute("UPDATE config SET payload=? WHERE id=1", (json.dumps(settings),))
row=DB.execute('SELECT payload FROM config WHERE id=1').fetchone(); cfg=Settings(**json.loads(row[0])) if row else Settings()
MODES=('profit','always','profit_depth','always_depth','tr_profit','tr_profit_depth','tr_hybrid_profit','tr_hybrid_profit_depth','atr5_profit','atr5_profit_depth',CLOSE_PATTERN_DEPTH, *EXTENDED_MODES, *LADDER_MODES)
def make_engine(mode): return (DepthPaper if mode.endswith('_depth') else Paper)(mode,cfg)
engines={m:make_engine(m) for m in MODES}
for m,e in engines.items():
    row=DB.execute('SELECT payload FROM state WHERE mode=?',(m,)).fetchone()
    if row:
        d=json.loads(row[0]); e.balance=d['balance']; e.position=d['position']; e.trades=d['trades']; e.wins=d['wins']; e.gp=d['gp']; e.gl=d['gl']; e.dd=d['drawdown_pct']/100; e.peak=d['peak']; e.rejected=d['rejected']; e.pending=d.get('pending') if d.get('pending',{} ) and d['pending']['kind']=='exit' else None
        e.risk_halt = d.get("risk_halt")
        if e.adaptive_micro:
            for sample in d.get("micro_cost_samples",[]): e.record_micro_cost(sample)
        if e.position: e.interrupt_excursion() # no observations during downtime
        if e.pending: e.pending['due']=0 # a fresh quote is required after restart
depth_market={'connected':False,'bid':None,'ask':None,'quote_ms':0,'error':'Connecting','nonce':None,'bid_levels':0,'ask_levels':0}
market={'connected':False,'symbol':'BTC','bid':None,'ask':None,'quote_ms':0,'last':None,'error':'Connecting','market_id':None}; last_sample=0
HOST='https://mainnet.zklighter.elliot.ai'; WS='wss://mainnet.zklighter.elliot.ai/stream?readonly=true'
def nowms(): return time.time_ns()//1000000
DB.executescript('''CREATE TABLE IF NOT EXISTS execution_events(id INTEGER PRIMARY KEY,mode TEXT NOT NULL,ts INTEGER NOT NULL,payload TEXT NOT NULL); CREATE INDEX IF NOT EXISTS execution_mode_id ON execution_events(mode,id);''')
DB.close()  # startup connection only; runtime writes belong to sqlite-writer
writer=StorageWriter(DB_PATH)
loop_lags=deque(maxlen=1200)
fill_timing={m:deque(maxlen=200) for m in MODES}
storage_fault=None

def state_op(e,trade=None,rejection=None,execution=None):
    return ('state',e.mode,e.state(),trade,rejection,execution,nowms())

def submit(ops,ack=False):
    global storage_fault
    try: return writer.submit(ops,ack=ack)
    except StorageError as exc:
        storage_fault=str(exc)
        for e in engines.values(): e.stop()
        raise

def persist(e,trade=None,rejection=None,execution=None):
    submit([state_op(e,trade,rejection,execution)])

async def monitor(tasks):
    global storage_fault
    loop=asyncio.get_running_loop()
    while True:
        start=loop.time()
        await asyncio.sleep(.05)
        loop_lags.append(max(0.,(loop.time()-start-.05)*1000))
        if writer.error or storage_fault:
            storage_fault=storage_fault or writer.error
            for e in engines.values(): e.stop()
            for task in tasks: task.cancel()
            market.update(connected=False,error=storage_fault)
            depth_market.update(connected=False,error=storage_fault)
            return

def distribution(values):
    values=sorted(values)
    return {'samples':len(values),'mean_ms':sum(values)/len(values) if values else None,
            'p95_ms':values[math.ceil(.95*len(values))-1] if values else None,
            'max_ms':values[-1] if values else None}

def record_timing(e,now,qt,due,started):
    # due and qt share the existing wall-clock timestamp convention.
    # Quote age includes any clock offset; it is not pure network latency.
    if due is not None:
        fill_timing[e.mode].append((now-due,now-qt,qt-due,(time.perf_counter()-started)*1000))

def performance():
    names=('overdue','quote_age','quote_after_due','engine_compute')
    return {'storage':writer.stats(),'storage_fault':storage_fault,
            'event_loop':distribution(loop_lags),
            'execution_attempts':{m:{name:distribution(row[i] for row in samples) for i,name in enumerate(names)} for m,samples in fill_timing.items()},
            'configured_latency_ms':cfg.latency_ms}

async def durable(ops):
    try:
        future=submit(ops,ack=True)
        # shield prevents HTTP cancellation from cancelling the writer's ACK.
        await asyncio.shield(asyncio.wrap_future(future))
    except StorageError as exc: raise HTTPException(503,str(exc)) from exc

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
                            submit([('quote',now,bid,ask)])
                            last_sample=now
                        for e in engines.values():
                            if isinstance(e,DepthPaper): continue
                            due=e.pending['due'] if e.pending else None
                            started=time.perf_counter() if due is not None else None
                            prior_risk = (e.peak, e.risk_halt)
                            event=e.quote(now,bid,ask,bs,az,qt)
                            if event:
                                record_timing(e,now,qt,due,started)
                                execution=dict(event=event['event'],position=e.position,trade=event.get('trade')) if not event.get('rejection') else None
                                persist(e,event.get('trade'),event.get('rejection'),execution)
                            elif prior_risk != (e.peak, e.risk_halt):
                                persist(e)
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
                                if isinstance(e,DepthPaper) and e.pending and e.pending['kind']=='entry' and now>e.pending['due']+cfg.max_quote_age_ms:
                                    q=e.pending; e.pending=None; e.rejected+=1
                                    persist(e,rejection=dict(mode=e.mode,reason='depth_quote_timeout',reasons=['depth_quote_timeout'],rejected_ms=now,signal_ms=q['signal_ms'],pattern=q['pattern'],side='long' if q['side']==1 else 'short',signal_price=q['signal_price'],rejected_count=e.rejected))
                                if closed and e.mode=='profit':
                                    submit([('candle',*closed)])
                                if before!=(e.position,e.pending): persist(e)
        except asyncio.CancelledError: raise
        except StorageError: return
        except Exception as exc:
            market.update(connected=False,error=str(exc),bid=None,ask=None,quote_ms=0)
            for e in engines.values(): e.gap(); persist(e)
            await asyncio.sleep(5)
async def depth_feed():
    while True:
        try:
            # Separate read-only socket; a depth error must not disconnect the baseline feed.
            mid=await asyncio.to_thread(discover)
            book=OrderBook()
            async with websockets.connect(WS,ping_interval=20,ping_timeout=20,open_timeout=10,max_size=8*1024*1024) as ws:
                await ws.send(json.dumps({'type':'subscribe','channel':f'order_book/{mid}'}))
                while True:
                    msg=json.loads(await asyncio.wait_for(ws.recv(),timeout=30)); now=nowms()
                    if msg.get('type')=='ping': await ws.send('{"type":"pong"}'); continue
                    if msg.get('type') in ('error','shutdown'): raise RuntimeError(str(msg))
                    if msg.get('channel')!=f'order_book:{mid}' or msg.get('type') not in ('subscribed/order_book','update/order_book'): continue
                    book.apply(msg)
                    qt=book.ts
                    if not book.bids or not book.asks or not 0<=now-qt<=cfg.max_quote_age_ms:
                        for e in engines.values():
                            if isinstance(e,DepthPaper): e.interrupt_excursion()
                        depth_market.update(connected=False,error='Empty or stale book',quote_ms=qt,bid=None,ask=None)
                        continue
                    bid=max(book.bids); ask=min(book.asks)
                    if bid>ask:
                        for e in engines.values():
                            if isinstance(e,DepthPaper): e.interrupt_excursion()
                        depth_market.update(connected=False,error='Crossed book',quote_ms=qt,bid=None,ask=None)
                        continue
                    depth_market.update(connected=True,error='',bid=bid,ask=ask,quote_ms=qt,nonce=book.nonce,bid_levels=len(book.bids),ask_levels=len(book.asks))
                    # No fills on a disconnected trade feed, nor with a stale snapshot.
                    if not market['connected'] or market['market_id']!=mid: continue
                    eligible=[]
                    for e in engines.values():
                        if not isinstance(e,DepthPaper): continue
                        prior_risk = (e.peak, e.risk_halt)
                        e.mark(bid,ask,now)
                        if prior_risk != (e.peak, e.risk_halt):
                            persist(e)
                        if e.pending and e.pending['kind']=='entry' and now>e.pending['due']+cfg.max_quote_age_ms:
                            q=e.pending; e.pending=None; e.rejected+=1
                            persist(e,rejection=dict(mode=e.mode,reason='depth_quote_timeout',reasons=['depth_quote_timeout'],rejected_ms=now,signal_ms=q['signal_ms'],pattern=q['pattern'],side='long' if q['side']==1 else 'short',signal_price=q['signal_price'],rejected_count=e.rejected))
                        if e.pending and now>=e.pending['due'] and qt>=e.pending['due']: eligible.append(e)
                    if eligible:
                        bids,asks=book.levels()
                        for e in eligible:
                            due=e.pending['due'] if e.pending else None
                            started=time.perf_counter() if due is not None else None
                            event=e.quote_depth(now,bids,asks,qt,book.nonce)
                            if event:
                                record_timing(e,now,qt,due,started)
                                execution=dict(event=event['event'],**event['execution']) if event.get('execution') else None
                                persist(e,event.get('trade'),event.get('rejection'),execution)
        except asyncio.CancelledError: raise
        except StorageError: return
        except Exception as exc:
            depth_market.update(connected=False,error=str(exc),bid=None,ask=None,quote_ms=0,nonce=None,bid_levels=0,ask_levels=0)
            # Drop outstanding entries; keep exits pending. Originals are unaffected.
            for e in engines.values():
                if isinstance(e,DepthPaper):
                    e.interrupt_excursion()
                    if e.pending and e.pending['kind']=='entry':
                        q=e.pending; e.pending=None; e.rejected+=1
                        persist(e,rejection=dict(mode=e.mode,reason='depth_feed_disconnected',reasons=['depth_feed_disconnected'],rejected_ms=nowms(),signal_ms=q['signal_ms'],pattern=q['pattern'],side='long' if q['side']==1 else 'short',signal_price=q['signal_price'],rejected_count=e.rejected))
                    e.watch=None
            await asyncio.sleep(5)

@asynccontextmanager
async def lifespan(app):
    await asyncio.to_thread(writer.start)
    tasks=[asyncio.create_task(f()) for f in (feed,depth_feed)] if os.environ.get('LIGHTERBOT_OFFLINE')!='1' else []
    watcher=asyncio.create_task(monitor(tasks))
    try: yield
    finally:
        for task in [*tasks,watcher]: task.cancel()
        await asyncio.gather(*tasks,watcher,return_exceptions=True)
        try:
            if not writer.error and not storage_fault:
                await durable([state_op(e) for e in engines.values()])
        finally:
            await asyncio.to_thread(writer.close)
app=FastAPI(title='LighterBot V1 — PAPER ONLY',lifespan=lifespan)
@app.get('/status')
async def status():
    return {'version':'1.3.10-ladder','paper_only':True,'market':dict(market,stale=nowms()-market['quote_ms']>cfg.max_quote_age_ms),'depth_market':dict(depth_market,stale=nowms()-depth_market['quote_ms']>cfg.max_quote_age_ms,max_entry_slippage_pct=ENTRY_SLIP_PCT,minimum_fill_fraction=MIN_FILL),'accounts':[e.state(*((depth_market['bid'],depth_market['ask']) if isinstance(e,DepthPaper) else (market['bid'],market['ask']))) for e in engines.values()]}
@app.get('/performance')
async def perf(): return performance()
@app.get('/settings')
async def settings(): return vars(cfg)
class Config(BaseModel):
    max_drawdown_pct:float=Field(10.0,gt=0,lt=100)
    capital:float=Field(1000,gt=0,le=1e7); risk_pct:float=Field(2,gt=0,le=100); buffer_pct:float=Field(.1,ge=0,lt=10); rr:float=Field(7,gt=0,le=100); extra_slip_pct:float=Field(0,ge=0,lt=10); fee_pct:float=Field(0,ge=0,lt=10); latency_ms:int=Field(300,ge=0,le=60000); max_quote_age_ms:int=Field(2000,gt=0,le=60000)
@app.post('/settings')
async def change(c:Config):
    global cfg
    if any(e.enabled or e.position or e.pending or e.trades for e in engines.values()): raise HTTPException(409,'Stop and reset all accounts before changing settings.')
    if writer.error or storage_fault: raise HTTPException(503,'Storage unavailable')
    cfg=Settings(**c.model_dump())
    for m in engines: engines[m]=make_engine(m)
    result=vars(cfg).copy()
    await durable([('config',result),*[state_op(e) for e in engines.values()]])
    return result
@app.post('/paper/{mode}/{action}')
async def control(mode:str,action:str):
    if mode not in engines: raise HTTPException(404,'Unknown mode')
    if writer.error or storage_fault: raise HTTPException(503,'Storage unavailable')
    e=engines[mode]
    ops=[]
    if action=='start':
        if e.risk_halt is not None:
            raise HTTPException(409,'Drawdown protection triggered. Inspect the account before resetting.')
        e.start()
    elif action=='stop': e.stop()
    elif action=='close':
        e.stop()
        if e.position: e.promote_exit('manual',nowms(),market['last'] or e.position['entry'])
    elif action=='reset':
        if e.enabled or e.position or e.pending: raise HTTPException(409,'Stop and close position before reset')
        ops.append(('reset',mode))
        engines[mode]=e=make_engine(mode)
    else: raise HTTPException(404,'Unknown action')
    result=deepcopy(e.state())
    await durable([*ops,state_op(e)])
    return result
def read_history(table,mode,limit,before_id):
    if table not in ('trades','rejected_trades','execution_events'): raise ValueError('Unknown history table')
    conditions=[]; args=[]
    if mode is not None: conditions.append('mode=?'); args.append(mode)
    if before_id is not None: conditions.append('id<?'); args.append(before_id)
    where=' WHERE '+' AND '.join(conditions) if conditions else ''
    columns='id,mode,ts,payload' if table=='execution_events' else 'id,payload'
    with closing(sqlite3.connect(DB_PATH,timeout=5)) as db:
        db.execute('PRAGMA query_only=ON')
        rows=db.execute('SELECT '+columns+' FROM '+table+where+' ORDER BY id DESC LIMIT ?',(*args,limit)).fetchall()
    if table=='execution_events': result=[dict(json.loads(payload),id=id,mode=m,ts=ts) for id,m,ts,payload in rows]
    else: result=[dict(json.loads(payload),id=id) for id,payload in rows]
    return JSONResponse(result)  # serialize large responses off the event loop as well

async def history(table,mode,limit,before_id):
    if mode is not None and mode not in engines: raise HTTPException(400,'Unknown mode')
    return await asyncio.to_thread(read_history,table,mode,limit,before_id)

@app.get('/trades')
async def trades(mode:str|None=None,limit:int=Query(1000,ge=1,le=1000),before_id:int|None=Query(None,gt=0)):
    return await history('trades',mode,limit,before_id)
@app.get('/executions')
async def executions(mode:str|None=None,limit:int=Query(100,ge=1,le=1000),before_id:int|None=Query(None,gt=0)):
    return await history('execution_events',mode,limit,before_id)
@app.get('/rejected')
async def rejected(mode:str|None=None,limit:int=Query(100,ge=1,le=1000),before_id:int|None=Query(None,gt=0)):
    return await history('rejected_trades',mode,limit,before_id)

def read_market(snapshot):
    with closing(sqlite3.connect(DB_PATH,timeout=5)) as db:
        db.execute('PRAGMA query_only=ON')
        candles=db.execute('SELECT * FROM candles ORDER BY ts DESC LIMIT 300').fetchall()
        quotes=db.execute('SELECT * FROM quotes ORDER BY ts DESC LIMIT 300').fetchall()
    return JSONResponse({'market':snapshot,'candles':candles,'quotes':quotes})
@app.get('/market')
async def data(): return await asyncio.to_thread(read_market,dict(market))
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
    dataset:str='BTCUSD_bitstamp_1min_2025.csv'; timeframe:int=1; cost_pct:float=Field(.01,ge=0,lt=10); mode:str='both'; delay_entry:bool=False; legacy_fills:bool=False; tr_execution:str='next_open'; tr_entry_filter:bool=True
BT_BASES=('tr_profit','tr_hybrid_profit','atr5_profit',*EXTENDED_MODES)
BT_LADDERS=tuple((base[:-6] if base.endswith('_depth') else base)+'_'+profile+('_depth' if base.endswith('_depth') else '') for base in BT_BASES for profile in ('defensive','balanced'))
BT_LADDER_MAP=dict(zip(BT_LADDERS,((base,profile) for base in BT_BASES for profile in (1,2))))
lock=asyncio.Lock()
def run_test(req,settings):
    tf=req.timeframe
    if tf<1 or 60%tf or req.mode not in ('both','profit','always','off','tr_profit','tr_hybrid_profit','atr5_profit','tr_compare','all_patterns_breakout_depth','all_patterns_close_depth','all_patterns_close_micro_depth','all_patterns_compare','close_tp_compare','ladder_compare',*BT_LADDERS) or req.tr_execution not in ('next_open','ohlc_touch'): raise ValueError('Invalid timeframe or mode')
    a,first,last,period_years=load_dataset(req.dataset)
    offset = (-first.minute)%tf
    if req.dataset != ALL_HISTORY and offset: raise ValueError('Misaligned data')
    if len(a)-offset<tf*3: raise ValueError('Insufficient data')
    first += timedelta(minutes=offset)
    a=a[offset:offset+(len(a)-offset)//tf*tf]; last=first+timedelta(minutes=len(a)-1)
    b=a if tf==1 else aggregate(a,tf); simple=patterns(b); extended=None; out=[]
    years = period_years or (len(a)/1440/365.2425)
    for name in (list(sum(((base,*BT_LADDERS[i*2:i*2+2]) for i,base in enumerate(BT_BASES)),())) if req.mode=='ladder_compare' else ['profit','always'] if req.mode=='both' else ['tr_profit','tr_hybrid_profit'] if req.mode=='tr_compare' else [ALL_BREAKOUT_DEPTH, ALL_CLOSE_DEPTH] if req.mode=='all_patterns_compare' else [ALL_CLOSE_DEPTH, ALL_CLOSE_MICRO_DEPTH] if req.mode=='close_tp_compare' else [req.mode]):
        m,profile=BT_LADDER_MAP.get(name,(name,0))
        if m in EXTENDED_MODES or m in ('tr_profit','tr_hybrid_profit','atr5_profit'):
            if m in EXTENDED_MODES:
                if extended is None: extended=extended_patterns(b)
                sig,lo,hi=extended
            else: sig,lo,hi=simple
            r=backtest_tr(a,b,sig,lo,hi,tf,req.cost_pct/200,req.cost_pct/200,settings.fee_pct/100,settings.capital,settings.risk_pct/100,req.tr_execution=='next_open',req.tr_entry_filter,m=='tr_hybrid_profit' or m in EXTENDED_MODES,m=='atr5_profit',m in (ALL_CLOSE_DEPTH, ALL_CLOSE_MICRO_DEPTH),MICRO_TARGET_FRACTION if m==ALL_CLOSE_MICRO_DEPTH else TR_TARGET_FRACTION,m==ALL_CLOSE_MICRO_DEPTH,profile,settings.max_drawdown_pct/100)
        else:
            sig,lo,hi=simple
            r=backtest(a,b,sig,lo,hi,tf,{'off':0,'profit':1,'always':2}[m],req.cost_pct/200,req.cost_pct/200,settings.fee_pct/100,settings.capital,settings.risk_pct/100,settings.buffer_pct/100,settings.rr,1,req.delay_entry,req.legacy_fills)
        out.append(dict(mode=name,**{k:float(v) if math.isfinite(v) else None for k,v in zip('equity return_pct drawdown_pct trades win_pct profit_factor avg_hold_min signals avg_win_usdc avg_loss_usdc wins drawdown_halted'.split(),r)}))
        if len(r)>8: out[-1]['drawdown_halted']=bool(r[11])
        equity = out[-1]['equity']
        cagr = 100 * math.expm1(math.log(equity/settings.capital)/years) if equity is not None and equity > 0 else (-100.0 if equity is not None else None)
        out[-1]['cagr_pct'] = cagr if cagr is not None and math.isfinite(cagr) else None
    return {'dataset':req.dataset,'bars':len(a),'first':str(first),'last':str(last),'period_years':years,'model':('TR scalping: '+('both sides next minute open; coarse delay stress test' if req.tr_execution=='next_open' else 'OHLC touch proxy; stop first on ambiguous bars; optimistic entry timing')+('; TR entry filter enabled' if req.tr_entry_filter else '; TR entry filter disabled')+'; no actual fills or funding' if req.mode in ('tr_profit','tr_hybrid_profit','atr5_profit','tr_compare','all_patterns_breakout_depth','all_patterns_close_depth','all_patterns_close_micro_depth','all_patterns_compare','close_tp_compare','ladder_compare',*BT_LADDERS) else 'OHLC research; not actual fills; no funding'),'close_entry_model':'First next-minute open after pattern close; no actual 300 ms fill' if req.mode in (*EXTENDED_MODES,'all_patterns_compare','close_tp_compare') else None,'micro_sl_model':'0.075 for first 30 completed trades; then clamp(0.05 + 10 * mean round-trip cost in percent points, 0.05, 0.20); constant input cost proxy plus fees; no observed historical depth' if req.mode in (ALL_CLOSE_MICRO_DEPTH,'close_tp_compare') else None,'ladder_model': 'Sequential partial market exits; at most one new target trigger per minute; existing stop first on ambiguous candles; runner ratchets on completed minute; costs per fill; initial stop retained; 10% default drawdown halt at minute close, liquidation next open, overshoot possible' if req.mode in (*BT_LADDERS,'ladder_compare') else None,'tr_max_drawdown_pct':settings.max_drawdown_pct,'request':req.model_dump(),'results':out}
@app.post('/backtest')
async def test(req:BacktestRequest):
    if lock.locked(): raise HTTPException(409,'Backtest already running')
    async with lock:
        try: return await asyncio.to_thread(run_test,req,cfg)
        except ValueError as exc: raise HTTPException(400,str(exc))
