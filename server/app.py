import asyncio, csv, json, os, sqlite3, time, urllib.request, math, logging
from datetime import datetime, timedelta, timezone
from contextlib import asynccontextmanager, closing
from collections import deque
from copy import deepcopy
from fastapi.responses import JSONResponse, Response
from session import GROUPS, group_matches, session_status, session_of, backtest_mask
from analytics import MarketRegime, analytics, to_csv, side_of, MULTI_TF
from storage import StorageWriter, StorageError
from research import NEW_MODES, TREND_MODES, CANDLE_TIMEFRAMES, CandleFrame, split_tf
from session import entry_allowed
from zoneinfo import ZoneInfo
from pathlib import Path
import numpy as np
import websockets
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field
from paper import Paper, TrendPaper, Settings, CLOSE_PATTERN_DEPTH, EXTENDED_MODES, ALL_BREAKOUT_DEPTH, ALL_CLOSE_DEPTH, ALL_CLOSE_MICRO_DEPTH, PROFITABLE_CLOSE_DEPTH, PROFITABLE_BREAKOUT_DEPTH, PROFITABLE_MODES, LADDER_MODES, MODES, ORIGINAL_MODES, split_direction
from depth import DepthPaper, OrderBook, ENTRY_SLIP_PCT, MIN_FILL
from v319 import NEW_MODES as V319_MODES, make_new, MixedPaper, FilteredDepth, label, japan_allowed
from warmup import recover, merge, LIMIT
from v320 import ACTIVE_NEW, SPECS, REMOVED, make as make320, label
from active_registry import load_active
from hourly_regime import hourly, fetch as fetch_hourly
from ui_metrics import main_metrics
from trading_costs import new_ledger, observe as observe_costs, summary as cost_summary
from v321 import NEW_MODES as V321_MODES, MAIN_MODES, SessionPaper, make as make321, label as label321
from v319 import LongTrendPaper, long_flags
from strategy import load_csv, aggregate, patterns, extended_patterns, profitable_patterns, backtest, backtest_tr, TR_TARGET_FRACTION, MICRO_TARGET_FRACTION

import study335 as study
if not study.ACTIVE and os.getenv('LIGHTERBOT_OFFLINE')!='1':
    raise RuntimeError('Use INSTALL.sh to launch the isolated paper335 instance')
from v321 import ALWAYS_328
SELECTED=set(study.SPEC['controls'])|set(study.TESTS)
ROOT=Path(os.environ.get('LIGHTERBOT_DATA',Path(__file__).resolve().parents[1]/'data')).resolve()
if study.ACTIVE:ROOT=ROOT/'paper335'
ROOT.mkdir(parents=True,exist_ok=True)
if study.ACTIVE and not (ROOT/'active_strategies.json').exists():
    if (ROOT/'lighterbot.sqlite3').exists():raise RuntimeError('Missing paper335 manifest')
    (ROOT/'active_strategies.json').write_text(json.dumps(dict(schema=1,active_modes=study.SPEC['controls']+list(study.TESTS))))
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
# A frozen allowlist is mandatory when upgrading a live legacy DB. Fresh installations
# run all new candidates; explicit legacy test mode is only available offline.
if os.environ.get('LIGHTERBOT_OFFLINE')=='1' and os.environ.get('LIGHTERBOT_LEGACY_TEST')=='1':
    ACTIVE_MODES=MODES
else:
    if study.KL_ACTIVE:
        target=ROOT/'active_strategies.json';old_manifest=json.loads(target.read_text())
        modes=old_manifest.get('active_modes',[])
        if old_manifest.get('schema')!=1 or len(modes)!=len(set(modes)) or set(modes) not in (study.ORIGINAL_IDS,study.ORIGINAL_IDS|set(study.KL_NEW_IDS),study.ORIGINAL_IDS|set(study.KL_NEW_IDS)|set(study.BEST8_IDS),study.ORIGINAL_IDS|set(study.KL_NEW_IDS)|set(study.BEST8_IDS)|set(study.SL20_IDS),study.ORIGINAL_IDS|set(study.KL_NEW_IDS)|set(study.BEST8_IDS)|set(study.SL20_IDS)|set(study.M21C_IDS),study.ORIGINAL_IDS|set(study.KL_NEW_IDS)|set(study.BEST8_IDS)|set(study.SL20_IDS)|set(study.M21C_IDS)|set(study.M21D_IDS),SELECTED):
            raise RuntimeError('KL migration only accepts exact 62, 69, 70, 74, 75, 76 or enabled 78 account inventory')
    ACTIVE_MODES=load_active(ROOT,DB,MODES,(*ACTIVE_NEW,*V321_MODES),REMOVED,V319_MODES,append=study.NEW_IDS if study.ACTIVE else V321_MODES)
    if study.ACTIVE and set(ACTIVE_MODES)!=SELECTED:raise RuntimeError('Unexpected paper335 inventory; refusing to alter existing run')

kl_shadow=None
kl_fault=None
if study.KL_ACTIVE:
    try:
        from adaptive38 import AdaptiveShadow
        kl_shadow=AdaptiveShadow(ROOT/'adaptive38_shadow.json',min_pf=int(os.environ.get('LIGHTERBOT_KL_MIN_PF','20')),tp_grid=json.loads(os.environ['LIGHTERBOT_KL_TP_GRID']) if 'LIGHTERBOT_KL_TP_GRID' in os.environ else None,latency_ms=cfg.latency_ms,max_quote_age_ms=cfg.max_quote_age_ms)
    except Exception as exc:
        kl_fault=str(exc)
        logging.getLogger('uvicorn.error').exception('KL shadow initialization failed; original 62 accounts unaffected')
def kl_call(method,*args,**kw):
    global kl_fault
    if kl_shadow is None or kl_fault is not None:return None
    try:return getattr(kl_shadow,method)(*args,**kw)
    except Exception as exc:
        kl_fault=str(exc)
        logging.getLogger('uvicorn.error').exception('KL shadow disabled; original 62 accounts unaffected')
        return None
def kl_gate(code):
    return kl_shadow is not None and kl_fault is None and bool(kl_call('allows',code))
def make_engine(mode):
    if mode in V321_MODES:
        e=make321(mode,cfg)
        if mode in study.KL_IDS:
            for leg in e.legs:
                leg.kl_gate=kl_gate
                if mode=='v321_r35_m38l':leg.kl_setting=lambda code:kl_call('setting',code) or (1.6,.16)
        if mode in study.BEST8_IDS:
            for leg in e.legs:
                leg.kl_setting=lambda code:study.BEST8_MAP[code]
        return e
    if mode in SPECS:return make320(mode,cfg)
    if mode in V319_MODES:return make_new(mode,cfg)
    if split_tf(mode)[0] in TREND_MODES:return TrendPaper(mode,cfg)
    return (DepthPaper if split_direction(mode)[0].endswith('_depth') else Paper)(mode,cfg)
# Do not silently abandon retired open positions. Stop/close in V1.3.17 first.
for old_mode,payload in DB.execute('SELECT mode,payload FROM state'):
    if old_mode not in ACTIVE_MODES:
        old=json.loads(payload)
        if old.get('position') or old.get('pending'):
            raise RuntimeError(f'Retired mode {old_mode} has an open/pending order; close it in the previous version before upgrade')
engines={m:make_engine(m) for m in ACTIVE_MODES}
frames={tf:CandleFrame(tf) for tf in CANDLE_TIMEFRAMES}
for m,e in engines.items():
    row=DB.execute('SELECT payload FROM state WHERE mode=?',(m,)).fetchone()
    if row:
        saved=json.loads(row[0]);e.restore_state(saved)
        if saved.get('cost_ledger',{}).get('schema')==1:e.cost_ledger=saved['cost_ledger']
def uses_depth(e):return isinstance(e,DepthPaper) and (not isinstance(e,MixedPaper) or e.depth_execution())
def set_regime(e,snapshot):
    if study.TESTS.get(e.mode,{}).get('entry_pattern_regimes') is not None:e.entry_regime_snapshot=snapshot
    if hasattr(e,"slope_scale"):
        e.current_regime=study.scaled_regime(e,frames[15].bars)
        return
    if isinstance(e,MixedPaper):e.set_regimes(snapshot)
    e.current_regime=snapshot[e.regime_key]['regime'] if isinstance(e,TrendPaper) else snapshot[MULTI_TF]['regime']
def account_state(e,bid=None,ask=None):
    d=e.state(bid,ask);d['display_name']=label321(e.mode) if e.mode in V321_MODES else label(e.mode)
    if not hasattr(e,'cost_ledger'):e.cost_ledger=new_ledger(nowms())
    if study.ACTIVE:
        t=study.TESTS.get(e.mode,{})
        d.update(study_group='PF paus' if e.mode in study.SPEC['paused'] else t.get('kind','Always' if e.mode in ALWAYS_328 else 'Kontroll' if e.mode in SELECTED else 'Arhiiv'),recommended=e.mode in SELECTED,study_ref=t.get('ref'),study_guard=t.get('guard'))
        if t.get('target_atr') is not None:
            from strategy import EXTENDED_NAMES,PATTERN_NAMES
            desc=[]
            for o in t['legs']:
                l=o['leg'];names=EXTENDED_NAMES if l['source'].startswith('all_patterns') else PATTERN_NAMES
                codes=l.get('patterns') or list(names)
                desc.append(f"{l['tf']}m {l['session']} · ATR({o['atr']}) · SL {o['mult']:g} × ATR · TP {t['target_atr']:g} × ATR · {len(codes)} mustrit: "+', '.join(names[i] for i in codes))
            d['strategy_details']=' | '.join(desc)+' · Trailing väljas'
        if t.get('display_rank'):
            d.update(main_rank=t['display_rank'],main_candidate=True,main_label=t['name'])
        elif 0<(d.get('main_rank') or 0)<=33:d['display_name']=f"MAIN {d['main_rank']} · "+d['display_name']
        if t.get('guard'):d['exit_model']='2 ATR14 '+t['guard']
        if t.get('cost_floor_pct') is not None:d['cost_floor_per_fill_pct']=t['cost_floor_pct']
        if t.get('be_trigger_pct'):d['exit_model']='trend_end_or_bot_stop_or_break_even';d['be_trigger_pct']=t['be_trigger_pct'];d['be_lock_pct']=t['be_lock_pct']
        if t.get('block_strong_bearish'):d['entry_regime_excluded']='strong_bearish'
        if t.get('position_risk_pct') is not None:d['position_risk_pct']=t['position_risk_pct']
        if t.get('entry_pattern_regimes') is not None:d['entry_pattern_regimes']=t['entry_pattern_regimes'];d['entry_regime_excluded']='bullish, bearish (pattern legs only)'
    d['cost_ledger']=deepcopy(e.cost_ledger)
    d['trading_costs']=cost_summary(e.cost_ledger,e.trades,e.position is not None)
    return d
log=logging.getLogger('uvicorn.error')

depth_market={'connected':False,'bid':None,'ask':None,'quote_ms':0,'error':'Connecting','nonce':None,'bid_levels':0,'ask_levels':0}
market={'connected':False,'symbol':'BTC','bid':None,'ask':None,'quote_ms':0,'last':None,'error':'Connecting','market_id':None}; last_sample=0
HOST='https://mainnet.zklighter.elliot.ai'; WS='wss://mainnet.zklighter.elliot.ai/stream?readonly=true'
def nowms(): return time.time_ns()//1000000
DB.executescript('''CREATE TABLE IF NOT EXISTS execution_events(id INTEGER PRIMARY KEY,mode TEXT NOT NULL,ts INTEGER NOT NULL,payload TEXT NOT NULL); CREATE INDEX IF NOT EXISTS execution_mode_id ON execution_events(mode,id);''')
minute_history=deque(reversed(DB.execute('SELECT * FROM candles ORDER BY ts DESC LIMIT 3915').fetchall()),maxlen=LIMIT)
if study.ACTIVE:study.update_minutes(minute_history)
regimes=MarketRegime(list(minute_history)[-1600:], slopes=tuple(float(os.environ.get(f'LIGHTERBOT_MA{n}_SLOPE_PCT',default)) for n,default in ((20,'.030'),(50,'.020'),(100,'.010'))), max_spread=float(os.environ.get('LIGHTERBOT_MA_SIDEWAYS_SPREAD_PCT','.10')))
# Existing writer contract is unchanged. Add query indexes without deleting history.
with DB:
    DB.execute('CREATE INDEX IF NOT EXISTS trades_mode_id ON trades(mode,id)')
    DB.execute('CREATE INDEX IF NOT EXISTS execution_ts ON execution_events(ts)')
    DB.execute('CREATE INDEX IF NOT EXISTS rejected_ts ON rejected_trades(ts)')
DB.close()  # startup connection only; runtime writes belong to sqlite-writer
writer=StorageWriter(DB_PATH)
warmup_status={"state":"waiting","backfilled":0,"error":None}
loop_lags=deque(maxlen=1200)
trade_compute=deque(maxlen=1200)
depth_compute=deque(maxlen=1200)
ticker_compute=deque(maxlen=1200)
fill_timing={m:deque(maxlen=100) for m in ACTIVE_MODES}
storage_fault=None

def state_op(e,trade=None,rejection=None,execution=None):
    return ('state',e.mode,account_state(e),trade,rejection,execution,nowms())

def submit(ops,ack=False):
    global storage_fault
    try: return writer.submit(ops,ack=ack)
    except StorageError as exc:
        storage_fault=str(exc)
        for e in engines.values(): e.stop()
        raise

def persist(e,trade=None,rejection=None,execution=None):
    if rejection is not None: rejection.setdefault('regime',regimes.snapshot(nowms()))
    submit([state_op(e,trade,rejection,execution)])

def enrich_execution(e,event,now,bid,ask,qt,previous_pending=None):
    if not event or event.get('rejection'): return None
    kind=event['event']; p=e.position if kind=='entry' else event.get('trade') or e.position
    snapshot=regimes.snapshot(now)
    x=dict(event=kind,**event.get('execution',{}))
    if p:
        side=side_of(p); x['side']=side
        x['action']='buy' if (side=='long')==(kind=='entry') else 'sell'
        x['entry_ms']=p['entry_ms'];x['signal_id']=p.get('signal_id');x['entry_style']=p.get('entry_style');x['timeframe']=p.get('timeframe',e.timeframe);x['leg']=p.get('leg')
        if kind=='entry':
            p['entry_regime']=snapshot; x['entry_regime']=snapshot
            x.setdefault('spread_pct',100*(ask-bid)/((ask+bid)/2)); x.setdefault('quote_age_ms',now-qt)
            x.setdefault('filled_qty_btc',p['qty']);x.setdefault('delay_ms',p['entry_delay_ms'])
            x.setdefault('fill_price',p['entry']); x.setdefault('slippage_pct',100*p['side']*(p['entry']-(ask if p['side']==1 else bid))/(ask if p['side']==1 else bid))
        else:
            x['exit_regime']=snapshot
            x['entry_regime']=p.get('entry_regime')
            if kind=='exit': p['exit_regime']=snapshot
        if not hasattr(e,'cost_ledger'):e.cost_ledger=new_ledger(now)
        observe_costs(e.cost_ledger,kind,p,event.get('trade'),x,bid,ask,previous_pending,e.cfg.fee_pct)
    return x

def checkpoint_failed_exit(e,now):
    # Persist the latest bounded counters at most once per 5 seconds per pending exit.
    p=e.position; q=e.pending
    if not p or not q or q['kind']!='exit': return
    d=q.get('exit_diag')
    if not d or not d['failed_attempts']: return
    if now-q.get('diagnostic_checkpoint_ms',0)>=5000 and q.get('diagnostic_checkpoint_count')!=d['failed_attempts']:
        q['diagnostic_checkpoint_ms']=now; q['diagnostic_checkpoint_count']=d['failed_attempts']; persist(e)


async def monitor(tasks):
    global storage_fault
    loop=asyncio.get_running_loop()
    next_log=loop.time()+60
    next_stats=loop.time()+10
    while True:
        start=loop.time()
        await asyncio.sleep(.05)
        loop_lags.append(max(0.,(loop.time()-start-.05)*1000))
        if loop.time()>=next_stats and not writer.error and not storage_fault:
            dirty=[e for e in engines.values() if e.stats_dirty]
            if dirty:
                submit([state_op(e) for e in dirty])
                for e in dirty:e.stats_dirty=False
            next_stats=loop.time()+10
        if loop.time()>=next_log:
            log.info('Research memory: %s; writer: %s',memory_status(),writer.stats());next_log=loop.time()+60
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

def memory_status():
    def read(path,keys):
        try:return {line.split(':',1)[0]:int(line.split()[1])*1024 for line in Path(path).read_text().splitlines() if line.split(':',1)[0] in keys}
        except (OSError,ValueError):return {}
    result=read('/proc/self/status',{'VmRSS','VmHWM','VmSwap'})|read('/proc/meminfo',{'MemTotal','MemAvailable','SwapTotal','SwapFree'})
    try:
        rel=next(line.split(':',2)[2] for line in Path('/proc/self/cgroup').read_text().splitlines() if line.startswith('0::'))
        cg=Path('/sys/fs/cgroup')/rel.lstrip('/')
        for key in ('memory.current','memory.peak','memory.max','memory.events'):
            try:
                raw=(cg/key).read_text().strip();result['cgroup_'+key]=int(raw) if raw.isdigit() else raw
            except OSError:pass
    except (OSError,StopIteration):pass
    return result

def performance():
    names=('overdue','quote_age','quote_after_due','engine_compute')
    return {'storage':writer.stats(),'storage_fault':storage_fault,
            'event_loop':distribution(loop_lags),
            'account_count':len(engines),'active_count':sum(e.enabled for e in engines.values()),
            'ticker_batch_compute':distribution(ticker_compute),'trade_batch_compute':distribution(trade_compute),'depth_batch_compute':distribution(depth_compute),
            'execution_attempts':{m:{name:distribution(row[i] for row in samples) for i,name in enumerate(names)} for m,samples in fill_timing.items()},
            'configured_latency_ms':cfg.latency_ms,'memory':memory_status()}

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
    last_error_log=float('-inf')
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
                        batch_started=time.perf_counter()
                        regime_snapshot=regimes.snapshot(now)
                        current_regime=regime_snapshot[MULTI_TF]['regime']
                        for e in engines.values():
                            if uses_depth(e): continue
                            set_regime(e,regime_snapshot)
                            due=e.pending['due'] if e.pending else None
                            started=time.perf_counter() if due is not None else None
                            prior_risk = (e.risk_halt,e.pending,e.enabled,(e.position or {}).get('be_armed_ms'))
                            previous_pending=e.pending
                            event=e.quote(now,bid,ask,bs,az,qt)
                            if event and event.get('rejection') and previous_pending:event['rejection'].setdefault('signal_id',previous_pending.get('signal_id'))
                            if event:
                                record_timing(e,now,qt,due,started)
                                execution=enrich_execution(e,event,now,bid,ask,qt,previous_pending)
                                if execution is not None: execution.update(position=e.position,trade=event.get('trade'))
                                persist(e,event.get('trade'),event.get('rejection'),execution)
                            elif prior_risk != (e.risk_halt,e.pending,e.enabled,(e.position or {}).get('be_armed_ms')):
                                persist(e)
                            else: checkpoint_failed_exit(e,now)
                        ticker_compute.append((time.perf_counter()-batch_started)*1000)
                    elif typ=='update/trade' and msg.get('channel')==f'trade:{mid}':
                        for t in sorted(msg.get('trades',[])+msg.get('liquidation_trades',[]),key=lambda t:(int(t['timestamp']),int(t['trade_id']))):
                            tid=int(t['trade_id']); ts=int(t['timestamp']); p=float(t['price'])
                            if tid in seen or (ts,tid)<=last_trade or not math.isfinite(p) or p<=0: continue
                            seen.add(tid); last_trade=(ts,tid)
                            if len(seen)>20000: seen={tid}
                            if abs(now-ts)>10000: continue
                            market['last']=p
                            batch_started=time.perf_counter()
                            for frame in frames.values():
                                if frame.bucket is None:frame.seed(minute_history,ts)
                                frame.tick(ts,p)
                            if kl_shadow is not None and any(engines[m].run_started_ms is not None for m in study.KL_IDS):
                                if any(f.gapped for f in frames.values()):kl_call('gap')
                                f=frames[15]
                                if f.closed and len(f.bars)>=11:
                                    from research import wilder
                                    from strategy import tr_stop_distance
                                    code,lo,hi=f.detector(True)
                                    atr=wilder(f.bars[-100:],10)
                                    if code and atr and atr>0:
                                        bar=f.bars[-1]
                                        kl_call('signal',str(f.closed[0]),int(code),1 if code>0 else -1,float(atr),now,float(bar[3]),equity=1000,entry_limit=float(tr_stop_distance(bar[1],bar[2],f.bars[-2][3])))
                            closed=frames[1].closed;ops=[]
                            if closed:
                                regimes.append(closed);minute_history.append(closed);ops.append(('candle',*closed))
                                if study.ACTIVE:study.update_minutes(minute_history)
                            regime_snapshot=regimes.snapshot(now)
                            current_regime=regime_snapshot[MULTI_TF]['regime']
                            for e in engines.values():
                                set_regime(e,regime_snapshot)
                                if frames[e.timeframe].gapped or isinstance(e,(MixedPaper,SessionPaper)) and any(f.gapped for f in frames.values()):e.gap();ops.append(state_op(e))
                                if isinstance(e,SessionPaper) and e.advance_capital(now):ops.append(state_op(e))
                                before=(e.position.copy() if e.position else None,e.pending)
                                previous_watch=e.watch
                                closed=e.tick_all(ts,p,now,frames) if isinstance(e,(MixedPaper,SessionPaper)) else e.tick(ts,p,now,frames[e.timeframe])
                                if e.signal_event:
                                    event=dict(e.signal_event,signal_ms=now,bar_ms=closed[0] if closed else None,settings=vars(e.cfg).copy(),balance=e.balance,run_started_ms=e.run_started_ms)
                                    ops.append(state_op(e,execution=event))
                                if previous_watch and previous_watch is not e.watch:
                                    if not (e.pending and e.pending.get('kind')=='entry' and e.pending.get('signal_id')==previous_watch.get('signal_id')):
                                        ops.append(state_op(e,execution=dict(event='signal_outcome',reason='watch_expired' if closed else 'entry_filter_changed',signal_id=previous_watch.get('signal_id'),pattern=previous_watch['pattern'],side=previous_watch['side'],timeframe=e.timeframe)))
                                if e.pending and e.pending.get('kind')=='entry' and before[1] is not e.pending:
                                    ops.append(state_op(e,execution=dict(event='signal_outcome',reason='entry_triggered',signal_id=e.pending.get('signal_id'),pattern=e.pending['pattern'],side=e.pending['side'],timeframe=e.legs[e.pending['leg']].timeframe if isinstance(e,SessionPaper) else e.timeframe,trigger_price=e.pending['signal_price'],signal_ms=e.pending['signal_ms'])))
                                if e.pending and e.pending['kind']=='entry' and now>e.pending['due']+cfg.max_quote_age_ms:
                                    q=e.pending; e.pending=None; e.rejected+=1
                                    ops.append(state_op(e,rejection=dict(mode=e.mode,reason='quote_timeout',reasons=['quote_timeout'],rejected_ms=now,signal_id=q.get('signal_id'),signal_ms=q['signal_ms'],pattern=q['pattern'],side='long' if q['side']==1 else 'short',signal_price=q['signal_price'],rejected_count=e.rejected,regime=regimes.snapshot(now))))
                                if before!=(e.position,e.pending): ops.append(state_op(e))
                            if ops:submit(ops)
                            trade_compute.append((time.perf_counter()-batch_started)*1000)
        except asyncio.CancelledError: raise
        except StorageError: return
        except Exception as exc:
            if time.monotonic()-last_error_log>=60:
                last_error_log=time.monotonic()
                log.warning('Ticker/trade feed reconnect: %s',exc,exc_info=True)
            market.update(connected=False,error=str(exc),bid=None,ask=None,quote_ms=0)
            kl_call('gap')
            for frame in frames.values():frame.reset()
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
                        kl_call('gap')
                        for e in engines.values():
                            if uses_depth(e): e.interrupt_excursion()
                        depth_market.update(connected=False,error='Empty or stale book',quote_ms=qt,bid=None,ask=None)
                        continue
                    bid=max(book.bids); ask=min(book.asks)
                    if bid>ask:
                        kl_call('gap')
                        for e in engines.values():
                            if uses_depth(e): e.interrupt_excursion()
                        depth_market.update(connected=False,error='Crossed book',quote_ms=qt,bid=None,ask=None)
                        continue
                    depth_market.update(connected=True,error='',bid=bid,ask=ask,quote_ms=qt,nonce=book.nonce,bid_levels=len(book.bids),ask_levels=len(book.asks))
                    # No fills on a disconnected trade feed, nor with a stale snapshot.
                    if not market['connected'] or market['market_id']!=mid:
                        kl_call('gap');continue
                    if kl_shadow is not None and kl_call('has_active'):
                        bids,asks=book.levels()
                        kl_call('quote',now,qt,bids,asks,fee_pct=cfg.fee_pct,extra_slip_pct=cfg.extra_slip_pct)
                    batch_started=time.perf_counter()
                    eligible=[]
                    regime_snapshot=regimes.snapshot(now)
                    for e in engines.values():
                        if not uses_depth(e): continue
                        set_regime(e,regime_snapshot)
                        prior_risk = (e.risk_halt,e.pending,e.enabled)
                        prior_day=e.capital_plan.day if isinstance(e,SessionPaper) and e.capital_plan else None
                        e.clear_outside_session(now)
                        e.mark(bid,ask,now)
                        if prior_risk != (e.risk_halt,e.pending,e.enabled) or (isinstance(e,SessionPaper) and e.capital_plan and prior_day!=e.capital_plan.day):
                            persist(e)
                        if e.pending and e.pending['kind']=='entry' and now>e.pending['due']+cfg.max_quote_age_ms:
                            q=e.pending; e.pending=None; e.rejected+=1
                            persist(e,rejection=dict(mode=e.mode,reason='quote_timeout',reasons=['quote_timeout'],rejected_ms=now,signal_id=q.get('signal_id'),signal_ms=q['signal_ms'],pattern=q['pattern'],side='long' if q['side']==1 else 'short',signal_price=q['signal_price'],rejected_count=e.rejected))
                        if e.pending and now>=e.pending['due'] and qt>=e.pending['due']: eligible.append(e)
                    if eligible:
                        bids,asks=book.levels()
                        for e in eligible:
                            due=e.pending['due'] if e.pending else None
                            started=time.perf_counter() if due is not None else None
                            previous_pending=e.pending
                            event=e.quote_depth(now,bids,asks,qt,book.nonce)
                            if event and event.get('rejection') and previous_pending:event['rejection'].setdefault('signal_id',previous_pending.get('signal_id'))
                            if event:
                                record_timing(e,now,qt,due,started)
                                execution=enrich_execution(e,event,now,bid,ask,qt,previous_pending)
                                persist(e,event.get('trade'),event.get('rejection'),execution)
                            else: checkpoint_failed_exit(e,now)
                    depth_compute.append((time.perf_counter()-batch_started)*1000)
        except asyncio.CancelledError: raise
        except StorageError: return
        except Exception as exc:
            depth_market.update(connected=False,error=str(exc),bid=None,ask=None,quote_ms=0,nonce=None,bid_levels=0,ask_levels=0)
            kl_call('gap')
            # Drop outstanding entries; keep exits pending. Originals are unaffected.
            for e in engines.values():
                if uses_depth(e):
                    e.interrupt_excursion()
                    if e.pending and e.pending['kind']=='entry':
                        q=e.pending; e.pending=None; e.rejected+=1
                        persist(e,rejection=dict(mode=e.mode,reason='depth_feed_disconnected',reasons=['depth_feed_disconnected'],rejected_ms=nowms(),signal_id=q.get('signal_id'),signal_ms=q['signal_ms'],pattern=q['pattern'],side='long' if q['side']==1 else 'short',signal_price=q['signal_price'],rejected_count=e.rejected))
                    e.watch=None
            await asyncio.sleep(5)

async def adaptive_worker():
    while True:
        try:
            mid=market['market_id']
            if mid is not None and not study.ready(nowms())['adaptive']:
                study.adaptive=await asyncio.to_thread(study.fetch_adaptive,mid,nowms())
        except Exception as exc:log.warning('Adaptive ATR history: %s',exc)
        await asyncio.sleep(30)
async def hourly_worker():
    # Separate read-only exchange candles; never fabricate bars or use open hourly candles.
    while True:
        try:
            now=nowms();mid=market['market_id']
            if mid is not None and not hourly.snapshot(now)['ready']:
                current=await asyncio.to_thread(fetch_hourly,mid,now)
                if current['end_ms']==nowms()//3600000*3600000:hourly.current=current;hourly.error=None
        except asyncio.CancelledError:raise
        except Exception as exc:
            hourly.error=str(exc);log.warning('Hourly regime warmup: %s',exc)
        await asyncio.sleep(10 if hourly.snapshot(nowms())['ready'] else 20)

async def warmup_worker():
    global regimes
    if os.environ.get('LIGHTERBOT_BACKFILL','1')!='1':
        warmup_status['state']='disabled';return
    while True:
        try:
            await asyncio.sleep(10)
            if not market['connected'] or market['market_id'] is None:continue
            live=frames[1];minute=live.last_minute
            if minute is None or minute!=nowms()//60000 or not live.full or not live.bar:continue
            if all(len(f.bars)>=255 for f in frames.values()):warmup_status['state']='ready';continue
            warmup_status.update(state='recovering',error=None)
            rows=await asyncio.to_thread(recover,market['market_id'],list(minute_history),minute)
            live=frames[1];current=live.last_minute
            if current is None or current!=nowms()//60000 or not live.full or not live.bar or not market['connected']:continue
            merged=merge(list(minute_history),rows,current)
            if not merged or merged[-1][0]!=(current-1)*60000:continue
            # Build replacements off current-minute OHLC. Restore only complete contiguous history.
            replacements={}
            livebar=list(live.bar)
            for tf,f in frames.items():
                fresh=CandleFrame(tf)
                if not fresh.seed(merged,current*60000) or len(fresh.bars)<=len(f.bars):continue
                if fresh.bar is None:fresh.bar=livebar.copy()
                else:
                    fresh.bar[1]=max(fresh.bar[1],livebar[1]);fresh.bar[2]=min(fresh.bar[2],livebar[2]);fresh.bar[3]=livebar[3]
                fresh.last_minute=current;fresh.closed=None;fresh.cache={};fresh.gapped=False
                replacements[tf]=fresh
            if replacements:
                minute_history.clear();minute_history.extend(merged)
                if study.ACTIVE:study.update_minutes(minute_history)
                regimes=MarketRegime(merged[-1600:],slopes=regimes.slopes,max_spread=regimes.max_spread)
                frames.update(replacements)
                snap=regimes.snapshot(nowms());ops=[]
                for e in engines.values():
                    # No orders from backfilled bars or artificial regime transitions.
                    set_regime(e,snap)
                    affected=e.timeframe in replacements or (1 in replacements and isinstance(e,DepthPaper)) or (isinstance(e,(MixedPaper,SessionPaper)) and any(x.tf in replacements for x in e.specs))
                    if not affected:continue
                    e.watch=None
                    if e.pending and e.pending['kind']=='entry':e.pending=None
                    if isinstance(e,MixedPaper):
                        if 1 in replacements:e.prev_short=e.regime_short=='strong_bearish';e.wait_short=False
                        for x in e.legs:x.watch=None
                    elif isinstance(e,SessionPaper):e.invalidate_signals()
                    elif isinstance(e,LongTrendPaper):
                        e.long_now,e.long_exit=long_flags(e.model,frames[e.timeframe].bars)
                        e.previous_long=e.long_now;e.previous_short=e.short_signal()
                    elif isinstance(e,TrendPaper):e.previous_regime=e.current_regime;e.deferred=None
                    e.bars=frames[e.timeframe].bars
                    if e.position or e.enabled:ops.append(state_op(e))
                if ops:submit(ops)
                warmup_status['backfilled']+=len(rows)
            warmup_status['state']='ready' if all(len(f.bars)>=255 for f in frames.values()) else 'partial'
            await asyncio.sleep(50 if not replacements else 10)
        except asyncio.CancelledError:raise
        except StorageError:return
        except Exception as exc:
            warmup_status.update(state='failed',error=str(exc));log.warning('Candle warmup recovery: %s',exc);await asyncio.sleep(60)

@asynccontextmanager
async def lifespan(app):
    await asyncio.to_thread(writer.start)
    log.info('Paper startup: restored enabled=%d/%d; risk_halted=%d; open_positions=%d; fresh feed warmup required',
             sum(e.enabled for e in engines.values()), len(engines),
             sum(e.risk_halt is not None for e in engines.values()),
             sum(e.position is not None for e in engines.values()))
    log.info('Paper startup active modes: %s', ', '.join(m for m,e in engines.items() if e.enabled) or 'none')
    tasks=[asyncio.create_task(f()) for f in (feed,depth_feed,warmup_worker,hourly_worker,*([adaptive_worker] if study.ACTIVE and any(x.get('regime',{}).get('adaptive') for x in study.TESTS.values()) else []))] if os.environ.get('LIGHTERBOT_OFFLINE')!='1' else []
    watcher=asyncio.create_task(monitor(tasks))
    try: yield
    finally:
        for task in [*tasks,watcher]: task.cancel()
        await asyncio.gather(*tasks,watcher,return_exceptions=True)
        kl_call('gap');kl_call('save')
        try:
            if not writer.error and not storage_fault:
                await durable([state_op(e) for e in engines.values()])
                log.info('Paper shutdown: saved %d accounts; enabled=%d; open=%d; pending=%d', len(engines), sum(e.enabled for e in engines.values()),sum(bool(e.position) for e in engines.values()),sum(bool(e.pending) for e in engines.values()))
        finally:
            await asyncio.to_thread(writer.close)
app=FastAPI(title='LighterBot V1 — PAPER ONLY',lifespan=lifespan)
# Read-only browser dashboard. Existing trading endpoints are unchanged.
from fastapi.responses import FileResponse
from dashboard_stats import WINDOWS as DASHBOARD_WINDOWS, report as dashboard_report
_dashboard_lock=asyncio.Lock()
_dashboard_cache={}
@app.get('/dashboard', include_in_schema=False)
@app.get('/dashboard/', include_in_schema=False)
async def dashboard():
    return FileResponse(Path(__file__).with_name('dashboard.html'), media_type='text/html', headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"})
@app.get('/study335/adaptive')
async def kl_report():
    if not study.KL_ACTIVE:raise HTTPException(404,'KL research is disabled')
    return {'paper_only':True,'fault':kl_fault,'report':kl_call('report')}

@app.get('/study334/parameters',include_in_schema=False)
@app.get('/study335/parameters')
async def parameters334():
    if not study.ACTIVE:raise HTTPException(404)
    return study.TESTS
@app.get('/dashboard/study')
async def study_page():
    if not study.ACTIVE:raise HTTPException(404)
    return FileResponse(Path(__file__).with_name('study.html'),media_type='text/html',headers={'Cache-Control':'no-store'})
@app.get('/dashboard/system')
async def dashboard_system():
    return {'memory':memory_status()}
@app.get('/dashboard/stats')
async def dashboard_stats(period:str='24h'):
    if period not in DASHBOARD_WINDOWS: raise HTTPException(400,'Unknown period')
    runs={m:e.run_started_ms for m,e in engines.items()}
    cached=_dashboard_cache.get(period)
    if cached and cached[0]==runs and time.monotonic()-cached[1]<20: return cached[2]
    if _dashboard_lock.locked(): raise HTTPException(429,'Dashboard report busy; retry later')
    async with _dashboard_lock:
        try: result=await asyncio.to_thread(dashboard_report, DB_PATH, runs, nowms(), period)
        except sqlite3.Error as exc: raise HTTPException(503,'Dashboard report temporarily unavailable') from exc
        _dashboard_cache[period]=(runs,time.monotonic(),result)
        return result
@app.get('/status')
async def status():
    asof=nowms()
    accounts=[account_state(e,*((depth_market['bid'],depth_market['ask']) if uses_depth(e) else (market['bid'],market['ask']))) for e in engines.values()]
    for a in accounts:
        a.pop('cost_ledger',None)
        if a.get('main_candidate'):a.update(main_metrics(a,asof))
    return {'study_control_group':'study' if study.ACTIVE else None,'recommended_count':len(SELECTED) if study.ACTIVE else None,'version':'1.3.35-study' if study.ACTIVE else '1.3.28-main50b-always','study_ready':study.ready(asof) if study.ACTIVE else {},'asof_ms':asof,'hourly_regime':hourly.snapshot(asof),'warmup':dict(warmup_status,bars={f'{tf}m':len(f.bars) for tf,f in frames.items()}),'japan_session':{'entry_open':japan_allowed(nowms()),'timezone':'Asia/Tokyo','window':'09:00–15:30 weekdays incl. lunch'},'usa_session':session_status(nowms()),'market_regime':regimes.snapshot(nowms()),'paper_only':True,'market':dict(market,stale=nowms()-market['quote_ms']>cfg.max_quote_age_ms),'depth_market':dict(depth_market,stale=nowms()-depth_market['quote_ms']>cfg.max_quote_age_ms,max_entry_slippage_pct=ENTRY_SLIP_PCT,minimum_fill_fraction=MIN_FILL),'accounts':accounts}
@app.get('/analytics')
async def trading_analytics(start_ms:int,end_ms:int,bucket:int=60,mode:str='all',direction:str='all',group:str='all',tf:str='1m',breakdown:str='timeline',format:str='json',combine:bool=False):
    if not (0<=start_ms<end_ms<=253402300799000 and end_ms-start_ms<=31*86400000): raise HTTPException(400,'Choose a date range of up to 31 days')
    if bucket not in (15,60) or direction not in ('all','long','short') or group not in GROUPS or tf not in ('1m','3m','5m','15m','1m_ma','3m_ma','5m_ma','15m_ma') or breakdown not in ('timeline','hour_of_day','weekday_hour','regime','session') or format not in ('json','csv'): raise HTTPException(400,'Invalid analytics filter')
    if mode!='all' and mode not in ACTIVE_MODES:
        with closing(sqlite3.connect(DB_PATH)) as db:
            if not db.execute('SELECT 1 FROM state WHERE mode=?',(mode,)).fetchone():raise HTTPException(400,'Unknown mode')
    if mode=='all' and not combine and breakdown=='timeline' and (end_ms-start_ms)//(bucket*60000)*len(ACTIVE_MODES)*2>25000: raise HTTPException(400,'Use a shorter period, a specific strategy or hour-of-day/regime grouping')
    if analytics_lock.locked(): raise HTTPException(409,'Analytics query already running')
    async with analytics_lock:
        def read():
            report=analytics(DB_PATH,start_ms,end_ms,bucket,mode,direction,group,tf,breakdown,combine)
            if format=='csv': return Response(to_csv(report['rows']),media_type='text/csv',headers={'Content-Disposition':'attachment; filename=lighterbot_analytics.csv'})
            return JSONResponse(report)
        return await asyncio.to_thread(read)
analytics_lock=asyncio.Lock()

@app.get('/analytics/pending')
async def pending_diagnostics():
    now=nowms()
    return {'timestamp_ms':now,'market_regime':regimes.snapshot(now),'pending_exits':[
        dict(mode=e.mode,side=side_of(e.position),action='sell' if e.position['side']==1 else 'buy',reason=e.pending['reason'],wait_ms=now-e.pending['signal_ms'],qty=e.position['qty'],diagnostics=e.pending.get('exit_diag'),feed_connected=(depth_market if uses_depth(e) else market)['connected'],quote_age_ms=now-(depth_market if uses_depth(e) else market)['quote_ms'])
        for e in engines.values() if e.position and e.pending and e.pending['kind']=='exit']}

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
    for m in engines:
        previous=engines[m];engines[m]=make_engine(m)
        if isinstance(engines[m],SessionPaper):engines[m].reset_capital_from(previous)
    result=vars(cfg).copy()
    await durable([('config',result),*[state_op(e) for e in engines.values()]])
    return result
class Experiment(BaseModel):
    atr14_mult:float|None=None
    rr:float|None=None
    trailing:bool=True
    trend_direction:bool=False
@app.get('/paper/{mode}/experiment')
async def get_experiment(mode:str):
    if mode not in engines:raise HTTPException(404,'Unknown mode')
    return engines[mode].experiment
@app.post('/paper/{mode}/experiment')
async def set_experiment(mode:str, c:Experiment):
    if mode not in engines:raise HTTPException(404,'Unknown mode')
    e=engines[mode]
    if e.enabled or e.position or e.pending:raise HTTPException(409,'Stop and close account first; history is retained')
    if c.atr14_mult not in (None,.5,1,1.5,2) or c.rr not in (None,2,3,4):raise HTTPException(400,'Unsupported research setting')
    if isinstance(e,(TrendPaper,MixedPaper,FilteredDepth,SessionPaper)):raise HTTPException(400,'Pure trend modes use trend exits and fixed slippage variants; price SL/TP experiments do not apply')
    if e.ladder_profile and (c.rr is not None or not c.trailing):raise HTTPException(400,'RR/trailing comparison is for non-ladder modes; ladder targets/locks are unchanged')
    if writer.error or storage_fault:raise HTTPException(503,'Storage unavailable')
    e.experiment=c.model_dump();await durable([state_op(e)]);return e.experiment

class CompoundChoice(BaseModel):
    rolling7:bool=False
@app.post('/capital/compound/{target}')
async def compound_choice(target:str,c:CompoundChoice):
    if writer.error or storage_fault:raise HTTPException(503,'Storage unavailable')
    selected=[e for e in engines.values() if isinstance(e,SessionPaper) and e.spec.rank and (target=='main' or e.mode==target)]
    if not selected:raise HTTPException(404,'Unknown MAIN account')
    blocked=[e.mode for e in selected if e.enabled or e.position or e.pending]
    if blocked:raise HTTPException(409,{'message':'Stop and close selected MAIN accounts first; no changes made','blocked':blocked})
    mode='rolling7' if c.rolling7 else 'weekly'
    for e in selected:e.configure_capital(mode)
    await durable([state_op(e) for e in selected])
    return {'compound_mode':mode,'changed':[e.mode for e in selected]}

@app.post('/paper/{mode}/{action}')
async def control(mode:str,action:str):
    if mode not in engines: raise HTTPException(404,'Unknown mode')
    if writer.error or storage_fault: raise HTTPException(503,'Storage unavailable')
    e=engines[mode]
    if mode in study.NEW_IDS and action in ('start','reset'):
        raise HTTPException(409,'Use the dedicated study335kl, study335best8 or study335sl20 or study335m21c or study335m21d or study335m21risk start group; reset is disabled')
    ops=[]
    if action=='start':
        if e.risk_halt is not None:
            raise HTTPException(409,'Drawdown protection triggered. Inspect the account before resetting.')
        if e.run_started_ms is None and not e.trades:e.run_started_ms=nowms()
        e.start()
    elif action=='stop': e.stop()
    elif action=='close':
        e.stop()
        if e.position: e.promote_exit('manual',nowms(),market['last'] or e.position['entry'])
    elif action=='reset':
        if e.enabled or e.position or e.pending: raise HTTPException(409,'Stop and close position before reset')
        # Reset account statistics, NOT historical trade rows. New run is date-tagged.
        previous=e
        engines[mode]=e=make_engine(mode);e.run_started_ms=nowms();e.experiment=previous.experiment.copy()
        if isinstance(e,SessionPaper):e.reset_capital_from(previous)
    else: raise HTTPException(404,'Unknown action')
    result=deepcopy(e.state())
    await durable([*ops,state_op(e)])
    return result
@app.post('/paper/group/{group}/{action}')
async def control_group(group:str,action:str,confirm:bool=False):
    # Legacy clients send group=all. Starting a study must only enable its planned cohort.
    kl_group=study.KL_ACTIVE and group=='study335kl' and action in ('start','stop')
    best8_group=study.BEST8_ACTIVE and group=='study335best8' and action in ('start','stop')
    sl20_group=study.SL20_ACTIVE and group=='study335sl20' and action in ('start','stop')
    m21c_group=study.M21C_ACTIVE and group=='study335m21c' and action in ('start','stop')
    m21d_group=study.M21D_ACTIVE and group=='study335m21d' and action in ('start','stop')
    m21risk_group=study.M21RISK_ACTIVE and group=='study335m21risk' and action in ('start','stop')
    batch=study.ACTIVE and group in ('study334','study335','study') and action in ('start','stop') or kl_group or best8_group or sl20_group or m21c_group or m21d_group or m21risk_group
    planned_start=study.ACTIVE and action=='start' and (batch or group in GROUPS)
    if planned_start:
        now=nowms()
        if not all(m['connected'] and now-m['quote_ms']<=cfg.max_quote_age_ms for m in (market,depth_market)) or not hourly.snapshot(now)['ready'] or min(len(f.bars) for f in frames.values())<206 or not all(v for k,v in study.ready(now).items() if k!='adaptive'):
            raise HTTPException(409,'Waiting for current feeds and closed candles')
    if not batch and (group not in GROUPS or action not in ('start','stop','close','reset')):
        raise HTTPException(404,'Unknown group or action')
    if writer.error or storage_fault: raise HTTPException(503,'Storage unavailable')
    selected=[e for e in engines.values() if (e.mode in SELECTED if batch else group_matches(e.mode,group) and (not planned_start or e.mode in SELECTED))]
    if kl_group:
        if action=='start' and (kl_fault is not None or kl_shadow is None):raise HTTPException(409,'KL shadow unavailable; inspect /study335/adaptive')
        selected=[e for e in selected if e.mode in study.KL_NEW_IDS]
    elif best8_group:selected=[e for e in selected if e.mode in study.BEST8_IDS]
    elif sl20_group:selected=[e for e in selected if e.mode in study.SL20_IDS]
    elif m21c_group:selected=[e for e in selected if e.mode in study.M21C_IDS]
    elif m21d_group:selected=[e for e in selected if e.mode in study.M21D_IDS]
    elif m21risk_group:selected=[e for e in selected if e.mode in study.M21RISK_IDS]
    elif action=='start':selected=[e for e in selected if e.mode not in study.NEW_IDS]
    changed=[]; skipped=[]; ops=[]
    if action=='reset':
        if any(e.mode in study.NEW_IDS for e in selected):raise HTTPException(409,'KL reset disabled to preserve adaptive evidence')
        if not confirm: raise HTTPException(400,'Reset starts a new account run and keeps trade history; pass confirm=true explicitly')
        blocked=[e.mode for e in selected if e.enabled or e.position or e.pending]
        if blocked: raise HTTPException(409,{'message':'Stop and close every selected account before reset; no accounts reset','blocked':blocked})
    for e in selected:
        if action=='start':
            if e.risk_halt is not None: skipped.append(e.mode); continue
            if e.enabled: continue
            if e.run_started_ms is None and not e.trades:e.run_started_ms=nowms()
            e.start()
        elif action=='stop': e.stop()
        elif action=='close':
            e.stop()
            if e.position: e.promote_exit('manual',nowms(),market['last'] or e.position['entry'])
        else:
            previous=e
            engines[e.mode]=e=make_engine(e.mode);e.run_started_ms=nowms();e.experiment=previous.experiment.copy()
            if isinstance(e,SessionPaper):e.reset_capital_from(previous)
        changed.append(e)
    if changed: await durable([*ops,*[state_op(e) for e in changed]])
    return {'group':group,'action':action,'changed':[e.mode for e in changed],'risk_halted_skipped':skipped,'selected':len(selected),'open_positions':[e.mode for e in selected if e.position],'pending_orders':[e.mode for e in selected if e.pending],'flat':not any(e.position or e.pending for e in selected)}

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
    # Retired mode trade history remains queryable.
    if mode is not None and mode not in engines:
        with closing(sqlite3.connect(DB_PATH)) as db:
            if not db.execute('SELECT 1 FROM state WHERE mode=?',(mode,)).fetchone():raise HTTPException(400,'Unknown mode')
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
BT_BASES=('tr_profit','tr_hybrid_profit','atr5_profit',ALL_BREAKOUT_DEPTH, ALL_CLOSE_DEPTH, ALL_CLOSE_MICRO_DEPTH)
BT_LADDERS=tuple((base[:-6] if base.endswith('_depth') else base)+'_'+profile+('_depth' if base.endswith('_depth') else '') for base in BT_BASES for profile in ('defensive','balanced','aggressive'))
BT_LADDER_MAP=dict(zip(BT_LADDERS,((base,profile) for base in BT_BASES for profile in (1,2,3))))
lock=asyncio.Lock()
def run_test(req,settings):
    tf=req.timeframe
    legacy_modes=tuple(m+s+t for m in ORIGINAL_MODES for s in ('','_long_only','_short_only') for t in ('','_usa_session'))
    if tf<1 or 60%tf or req.mode not in ('both','profit','always','off','tr_profit','tr_hybrid_profit','atr5_profit','tr_compare','all_patterns_breakout_depth','all_patterns_close_depth','all_patterns_close_micro_depth',*PROFITABLE_MODES,'profitable_patterns_compare','all_patterns_compare','close_tp_compare','ladder_compare',*BT_LADDERS,*MODES,*legacy_modes) or req.tr_execution not in ('next_open','ohlc_touch'): raise ValueError('Invalid timeframe or mode')
    if split_tf(req.mode)[0] in (*NEW_MODES,*TREND_MODES) or split_tf(req.mode)[1]!=1: raise ValueError('New research modes require paper trading or signal replay; legacy OHLC backtest cannot represent their filters')
    a,first,last,period_years=load_dataset(req.dataset)
    offset = (-first.minute)%tf
    if req.dataset != ALL_HISTORY and offset: raise ValueError('Misaligned data')
    if len(a)-offset<tf*3: raise ValueError('Insufficient data')
    first += timedelta(minutes=offset)
    a=a[offset:offset+(len(a)-offset)//tf*tf]; last=first+timedelta(minutes=len(a)-1)
    b=a if tf==1 else aggregate(a,tf); simple=patterns(b); extended=None; out=[]
    years = period_years or (len(a)/1440/365.2425)
    for name in (list(sum(((base,*BT_LADDERS[i*3:i*3+3]) for i,base in enumerate(BT_BASES)),())) if req.mode=='ladder_compare' else ['profit','always'] if req.mode=='both' else ['tr_profit','tr_hybrid_profit'] if req.mode=='tr_compare' else [ALL_BREAKOUT_DEPTH, ALL_CLOSE_DEPTH, *PROFITABLE_MODES] if req.mode=='profitable_patterns_compare' else [ALL_BREAKOUT_DEPTH, ALL_CLOSE_DEPTH] if req.mode=='all_patterns_compare' else [ALL_CLOSE_DEPTH, ALL_CLOSE_MICRO_DEPTH] if req.mode=='close_tp_compare' else [req.mode]):
        original,side=split_direction(name)
        session_args=(backtest_mask(first,len(a)),) if session_of(name)=='usa' else ()
        m,profile=BT_LADDER_MAP.get(original,(original,0))
        if original in ORIGINAL_MODES:
            probe=Paper(original,settings)
            m,profile=probe.base_mode,probe.ladder_profile
            if m not in (*EXTENDED_MODES,CLOSE_PATTERN_DEPTH): m=m.removesuffix('_depth')
        if m in (*EXTENDED_MODES,CLOSE_PATTERN_DEPTH) or m in ('tr_profit','tr_hybrid_profit','atr5_profit'):
            if m in PROFITABLE_MODES:
                sig,lo,hi=profitable_patterns(b)
            elif m in EXTENDED_MODES:
                if extended is None: extended=extended_patterns(b)
                sig,lo,hi=extended
            else: sig,lo,hi=simple
            if side: sig=np.where(sig==side,sig,0)
            r=backtest_tr(a,b,sig,lo,hi,tf,req.cost_pct/200,req.cost_pct/200,settings.fee_pct/100,settings.capital,settings.risk_pct/100,req.tr_execution=='next_open',req.tr_entry_filter,m=='tr_hybrid_profit' or m in (*EXTENDED_MODES,CLOSE_PATTERN_DEPTH),m=='atr5_profit',m in (CLOSE_PATTERN_DEPTH, ALL_CLOSE_DEPTH, ALL_CLOSE_MICRO_DEPTH, PROFITABLE_CLOSE_DEPTH),MICRO_TARGET_FRACTION if m==ALL_CLOSE_MICRO_DEPTH else TR_TARGET_FRACTION,m==ALL_CLOSE_MICRO_DEPTH,profile,settings.max_drawdown_pct/100,*session_args)
        else:
            sig,lo,hi=simple
            if side: sig=np.where(sig==side,sig,0)
            r=backtest(a,b,sig,lo,hi,tf,{'off':0,'profit':1,'always':2}[m],req.cost_pct/200,req.cost_pct/200,settings.fee_pct/100,settings.capital,settings.risk_pct/100,settings.buffer_pct/100,settings.rr,1,req.delay_entry,req.legacy_fills,*session_args)
        out.append(dict(mode=name,session=session_of(name),direction={0:'both',1:'long',-1:'short'}[side],**{k:float(v) if math.isfinite(v) else None for k,v in zip('equity return_pct drawdown_pct trades win_pct profit_factor avg_hold_min signals avg_win_usdc avg_loss_usdc wins drawdown_halted'.split(),r)}))
        if len(r)>8: out[-1]['drawdown_halted']=bool(r[11])
        equity = out[-1]['equity']
        cagr = 100 * math.expm1(math.log(equity/settings.capital)/years) if equity is not None and equity > 0 else (-100.0 if equity is not None else None)
        out[-1]['cagr_pct'] = cagr if cagr is not None and math.isfinite(cagr) else None
    requested_original,_=split_direction(req.mode)
    requested_probe=Paper(requested_original,settings) if requested_original in ORIGINAL_MODES else None
    meta_mode=requested_probe.base_mode if requested_probe else requested_original
    if meta_mode not in (*EXTENDED_MODES,CLOSE_PATTERN_DEPTH): meta_mode=meta_mode.removesuffix('_depth')
    return {'dataset':req.dataset,'bars':len(a),'first':str(first),'last':str(last),'period_years':years,'model':('TR scalping: '+('both sides next minute open; coarse delay stress test' if req.tr_execution=='next_open' else 'OHLC touch proxy; stop first on ambiguous bars; optimistic entry timing')+('; TR entry filter enabled' if req.tr_entry_filter else '; TR entry filter disabled')+'; no actual fills or funding' if meta_mode in ('tr_profit','tr_hybrid_profit','atr5_profit',CLOSE_PATTERN_DEPTH,'tr_compare','all_patterns_breakout_depth','all_patterns_close_depth','all_patterns_close_micro_depth',*PROFITABLE_MODES,'profitable_patterns_compare','all_patterns_compare','close_tp_compare','ladder_compare',*BT_LADDERS) else 'OHLC research; not actual fills; no funding'),'close_entry_model':'First next-minute open after pattern close; no actual 300 ms fill' if meta_mode in (CLOSE_PATTERN_DEPTH,ALL_CLOSE_DEPTH,ALL_CLOSE_MICRO_DEPTH,PROFITABLE_CLOSE_DEPTH,'all_patterns_compare','close_tp_compare','profitable_patterns_compare') else None,'micro_sl_model':'0.075 for first 30 completed trades; then clamp(0.05 + 10 * mean round-trip cost in percent points, 0.05, 0.20); constant input cost proxy plus fees; no observed historical depth' if meta_mode in (ALL_CLOSE_MICRO_DEPTH,'close_tp_compare') else None,'ladder_model': 'Sequential partial market exits; at most one new target trigger per minute; existing stop first on ambiguous candles; runner and aggressive +0.10% lock ratchet on completed minute; costs per fill; initial stop retained until configured lock; 10% default drawdown halt at minute close, liquidation next open, overshoot possible' if requested_original in (*BT_LADDERS,'ladder_compare') or (requested_probe and requested_probe.ladder_profile) else None,'tr_max_drawdown_pct':settings.max_drawdown_pct,'request':req.model_dump(),'results':out}
@app.post('/backtest')
async def test(req:BacktestRequest):
    if lock.locked(): raise HTTPException(409,'Backtest already running')
    async with lock:
        try: return await asyncio.to_thread(run_test,req,cfg)
        except ValueError as exc: raise HTTPException(400,str(exc))

@app.get('/study334/patterns/{mode}',include_in_schema=False)
@app.get('/study335/patterns/{mode}')
async def patterns334(mode:str):
    if not study.ACTIVE or mode not in engines:raise HTTPException(404)
    return await asyncio.to_thread(study.pattern_report,DB_PATH,mode,engines[mode].run_started_ms)
