"""Offline verified entrypoint. Uses temporary storage and never fetches market data."""
import os,sys,subprocess,tempfile,asyncio,math
from pathlib import Path
if len(sys.argv)==1:
    with tempfile.TemporaryDirectory(prefix='lighterbot-paper335-check-') as d:
        old=Path(d)/'lighterbot.sqlite3';old.write_bytes(b'old database sentinel')
        env=dict(os.environ,LIGHTERBOT_DATA=d,LIGHTERBOT_OFFLINE='1',LIGHTERBOT_V335='1',LIGHTERBOT_LEGACY_TEST='0',NUMBA_DISABLE_JIT='1')
        for action in ('start','restore'):
            subprocess.run([sys.executable,__file__,action],env=env,check=True)
        assert old.read_bytes()==b'old database sentinel'
    subprocess.run([sys.executable,str(Path(__file__).with_name('check_feed335.py'))],check=True)
    print('PASS 335 isolated startup, 62 accounts, fixtures, persistent restart; old DB untouched')
    sys.exit(0)

assert os.environ['LIGHTERBOT_OFFLINE']=='1' and os.environ['LIGHTERBOT_V335']=='1'
sys.path.insert(0,str(Path(__file__).resolve().parent/'server'))
import app as a,study335 as s
from strategy import EXTENDED_NAMES
from datetime import datetime,timezone
from types import SimpleNamespace
from dataclasses import replace
from paper import Settings,TrendPaper
from v321 import SessionPaper,SMALeg
from trend335 import StudyTrendPaper
def ts(iso):return int(datetime.fromisoformat(iso).replace(tzinfo=timezone.utc).timestamp()*1000)
USA=ts('2026-12-28T15:00:00');OUT=ts('2026-12-27T15:00:00')
def close(a,b):assert math.isclose(a,b,abs_tol=1e-8,rel_tol=1e-8),(a,b)
def mode(q):return 'v321_r35_m'+q.lower()
def make(q):return a.make_engine(mode(q))
ALL=set(EXTENDED_NAMES);I=ALL-{1,-9,-3,-14};J=I-{-2}
cases={'38A':(ALL,.8,.16),'38B':(ALL,.3,.16),'38F':(ALL-{1},1.6,.16),'38F1':(ALL-{1},.8,.16),'38F2':(ALL-{1},.3,.16),
'38G':(ALL-{1,-9},1.6,.16),'38G1':(ALL-{1,-9},.8,.16),'38G2':(ALL-{1,-9},.3,.16),'38H':({2,5,11,-12,-2,-15},1.6,.16),
'38I':(I,1.6,.16),'38I1':(I,.8,.16),'38I2':(I,.3,.16),'38I3':(I,1.4,.4),'38J':(J,1.6,.16),'38J1':(J,.8,.16),'38J2':(J,.3,.16)}
def frame(tf,code,now=USA):
    bar=[100,100.1,99.9,100]
    return SimpleNamespace(bars=[bar]*260,closed=(now-tf*60000,*bar),bucket=now//(tf*60000),bar=bar,cache={},atr=lambda n:.2,detector=lambda extended:(code,99.9,100.1))
def check_pattern(e,tf,code,allowed,now=USA,sl=None,tp=None):
    e.start();f=frame(tf,code,now)
    e.tick_all(now,100,now,{tf:f})
    if not allowed:
        assert e.pending is None and e.watch is None,(e.mode,code,e.pending,e.watch)
        return
    assert e.pending and e.pending['entry_style']=='close',(e.mode,code,e.pending)
    due=e.pending['due'];side=1 if code>0 else -1
    assert e.quote_depth(due-1,[(99.999,50)],[(100.001,50)],due-1,1) is None
    r=e.quote_depth(due,[(99.999,50)],[(100.001,50)],due,2)
    assert r and r['event']=='entry',(e.mode,code,r)
    p=e.position;assert p['side']==side
    if sl is not None:
        close(side*(p['entry']-p['stop']),.2*sl)
        close(side*(p['target']-p['entry']),.2*tp)
    # Position target/stop uses originating leg even if session changes.
    assert p['leg'] is not None
async def check():
    async with a.lifespan(a.app):
        state=await a.status()
        assert state['version']=='1.3.35-study' and state['paper_only'] is True
        assert set(a.engines)==a.SELECTED and len(a.engines)==len(a.SELECTED)==62
        assert len(state['accounts'])==62 and all(x['recommended'] for x in state['accounts'])
        if sys.argv[1]=='restore':
            assert {m for m,e in a.engines.items() if e.enabled}==a.SELECTED
            return
        assert not any(e.enabled for e in a.engines.values())
        try:await a.control_group('study335','start')
        except a.HTTPException as e:assert e.status_code==409
        else:raise AssertionError('Start allowed without fresh market data')
        now=USA//3600000*3600000
        a.nowms=lambda:now
        for m in (a.market,a.depth_market):m.update(connected=True,quote_ms=now)
        a.hourly.current=dict(end_ms=now,atr14_pct=1.1,chop14=35,er14=.4)
        src=[(now-i*60000,100,101,99,100) for i in range(3915,0,-1)]
        s.update_minutes(src)
        for f in a.frames.values():f.seed(src,now)
        r=await a.control_group('study335','start')
        assert len(r['changed'])==62
        assert not (await a.control_group('all','start'))['changed']
        assert all(e.enabled for e in a.engines.values())
        print('PASS exact 62 account startup/readiness/repeated start')
        # New accounts have intended controls and no duplicate aliases.
        configs=s.TESTS
        assert all(t.get('ref','') in a.engines or not t.get('ref') for t in configs.values())
        e=a.make_engine('v321_r29_m38')
        assert e.timeframe==15 and e.legs[0].experiment['atr_period']==10
        assert e.legs[0].experiment['atr14_mult']==1.6 and e.legs[0].experiment['rr']==.1
        for q,(codes,sl,tp) in cases.items():
            e=make(q);leg=e.legs[0]
            assert e.timeframe==15 and e.specs[0].session=='continuous' and e.specs[0].side==0
            assert set(leg.pattern_filter)==codes
            assert leg.experiment['atr_period']==10 and not leg.experiment['trailing']
            close(leg.experiment['atr14_mult'],sl);close(leg.experiment['rr']*sl,tp)
            for code in ALL:
                check_pattern(make(q),15,code,code in codes,sl=sl,tp=tp)
        print('PASS MAIN38 16 variants, all 608 per-pattern gate/fill cases incl LONG/SHORT SL/TP and latency')
        for q,sl in [('44A',2.5),('44B',2.25)]:
            for code in (1,2,3,-1,-2,-3):
                check_pattern(make(q),1,code,code!=1,sl=sl,tp=.3)
        for clock,ok in [(USA,{2,-2}),(OUT,{-1})]:
            for code in (1,2,3,-1,-2,-3):
                check_pattern(make('44G'),1,code,code in ok,clock,2.5,.3)
        for q in ('v321_r29_43ctf15',mode('43D')):
            e=a.make_engine(q);assert len(e.specs[0].patterns)==27 and e.entry_leg(USA)==0
            assert e.entry_leg(OUT)==(0 if q==mode('43D') else None)
            assert e.legs[0].experiment['atr_period']==5
            check_pattern(e,15,2,True,USA,1.1,.11)
        print('PASS MAIN44A/B/G and 43C/D session and fill tests')
        # Source mapping and fixed regime gating on exact 4 slot indices.
        for q,exp in [('21A',[[2,-2,-3],[-1],[],[1,2,-2,3,-3]]),('22A',[[1,-2,3,-3],[],[],[1,2,-2,3,-3]]),('22C',[[1,-2,3],[],[],[2,3]])]:
            e=make(q);assert [list(x.patterns) for x in e.specs]==exp
        b=make('21B');assert b.legs[0].allowed_side==-1 and b.legs[2].allowed_side==-1
        # 21B only uses outside trend; USA reverse uses Bollinger; no EMA or lowvol.
        for clock,expected in [(OUT,0),(USA,None)]:
            a.hourly.current=dict(end_ms=clock//3600000*3600000,atr14_pct=1.1,chop14=35,er14=.4)
            assert b.entry_leg(clock)==expected,(clock,b.entry_leg(clock))
        a.hourly.current=dict(end_ms=USA//3600000*3600000,atr14_pct=1.1,chop14=55,er14=.1)
        assert b.entry_leg(USA)==2
        e=make('22D')
        for x,c,er,expected in [(.59,40,.4,None),(.6,50,.2,3),(.8999,50,.2,3),(.9,40,.4,None),(.7,51,.4,None),(.7,40,.19,None)]:
            a.hourly.current=dict(end_ms=OUT//3600000*3600000,atr14_pct=x,chop14=c,er14=er)
            assert e.entry_leg(OUT)==expected,(x,c,er,e.entry_leg(OUT))
        assert e.initial_equity==a.engines['v321_main22_main18_low_vol_2m'].initial_equity
        assert make('22B').legs[0].allowed_side==-1
        for q,ref in [('25A','v321_r29_opt25_79323'),('26A','v321_r29_opt26_47842')]:
            e=make(q);assert e.initial_equity==a.engines[ref].initial_equity
            for i,leg in enumerate(e.legs):
                assert isinstance(leg,SMALeg) and leg.sma_params==(20,50,200,5) and leg.leg_spec.rr==2.
                assert leg.allowed_side==(-1 if i==0 else 1)
                leg.start();leg.refresh=lambda f:None
                # Generate both edges; forbidden must never become pending.
                leg.edges=(i==0,i==1);clock=OUT if i==0 else USA
                leg.tick(clock,100,clock,frame(leg.timeframe,2,clock));assert leg.pending is None
                leg.edges=(i==1,i==0)
                leg.tick(clock,100,clock,frame(leg.timeframe,2,clock));assert leg.pending and leg.pending['side']==leg.allowed_side
        print('PASS MAIN21/22 slot/gates and MAIN25/26 actual directional SMA entry')
        # New cost-floor controls compared to exact native original signal logic.
        for q,ref in [('54','trend_extended'),('55','trend_early')]:
            e=make(q);old=a.make_engine(ref);assert type(old)==TrendPaper and isinstance(e,StudyTrendPaper)
            for reg in ('warming','neutral','bullish','strong_bullish','bearish','strong_bearish'):
                assert e.signal_side(reg)==old.signal_side(reg) and e.hold_side(reg)==old.hold_side(reg)
            assert e.cfg.capital==1000 and e.cost_floor_pct==.0032
            close(e.execution_price(100,100,1),100.0032)
            close(e.execution_price(100,100,-1),99.9968)
            close(e.execution_price(99.9,100.1,1),100.1)
            close(e.execution_price(99.9,100.1,-1),99.9)
            # Fee included in floor; preserve higher fees and slip.
            e.cfg=replace(e.cfg,fee_pct=.002)
            buy=e.execution_price(100,100,1);sell=e.execution_price(100,100,-1)
            close(buy*1.00002-100,.0032);close(100-sell*.99998,.0032)
        e=make('55A');e.start();e.previous_regime='neutral';e.current_regime='strong_bearish'
        e.tick(OUT,100,OUT);assert not e.pending
        e.current_regime='bearish';e.tick(OUT+1,100,OUT+1);assert not e.pending
        e.current_regime='neutral';e.tick(OUT+2,100,OUT+2)
        e.current_regime='bearish';e.tick(OUT+3,100,OUT+3)
        assert e.pending and e.pending['side']==-1
        due=e.pending['due'];assert e.quote(due,100,100,50,50,due)['event']=='entry'
        e.current_regime='strong_bearish';e.tick(due+1,100,due+1);assert e.position and not e.pending
        for side in (-1,1):
            e=make('55B');e.start();e.previous_regime='neutral';e.current_regime='bullish' if side==1 else 'bearish'
            e.tick(OUT,100,OUT);due=e.pending['due'];assert e.quote(due,100,100,50,50,due)['event']=='entry'
            p=e.position;entry=p['entry'];assert p['stop'] is None
            before=entry*(1+side*.0019);e.quote(due+1,before,before,50,50,due+1);assert p['stop'] is None
            arm=entry*(1+side*.0021);e.quote(due+2,arm,arm,50,50,due+2)
            close(p['stop'],entry*(1+side*.0001));assert p['be_armed_ms']==due+2
            restored=make('55B');restored.restore_state(e.state());assert restored.position['be_armed_ms']==due+2
            hit=p['stop'];assert e.quote(due+3,hit,hit,50,50,due+3) is None
            assert e.pending['reason']=='paper_break_even_stop' and e.pending['due']==due+3+e.cfg.latency_ms
            end=e.pending['due'];gap=entry*(1-side*.001);r=e.quote(end,gap,gap,50,50,end)
            assert r['event']=='exit' and r['trade']['reason']=='paper_break_even_stop' and r['trade']['pnl']<0
        print('PASS MAIN54/55 costs, Strong Bearish entry-only filter, symmetric delayed BE, restart and gap loss')
asyncio.run(check())
