import os,tempfile,asyncio,sys,json,math,random,subprocess
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent/'server'))
if len(sys.argv)==1:
    with tempfile.TemporaryDirectory() as d:
        os.environ.update(LIGHTERBOT_DATA=d,LIGHTERBOT_OFFLINE='1',LIGHTERBOT_V334='1',LIGHTERBOT_LEGACY_TEST='0')
        old=Path(d)/'lighterbot.sqlite3'
        old.write_bytes(b'old')
        for action in ['start','restore']:subprocess.run([sys.executable,__file__,action],check=True)
        assert old.read_bytes()==b'old'
    print('PASS 334')
    sys.exit()
assert os.getenv('LIGHTERBOT_OFFLINE')=='1' and os.getenv('LIGHTERBOT_V334')=='1'
import app as a, study334 as s
async def check():
    async with a.lifespan(a.app):
        d=await a.status()
        assert len(a.engines)==481 and len(a.SELECTED)==276 and a.SELECTED<=a.engines.keys()
        if sys.argv[1]=='restore':
            assert {m for m,e in a.engines.items() if e.enabled}==a.SELECTED
            return
        assert not any(e.enabled for e in a.engines.values())
        try:await a.control_group('all','start')
        except a.HTTPException as e:assert e.status_code==409
        else:raise AssertionError
        now=1797854400000
        now=now//3600000*3600000
        a.nowms=lambda:now
        for m in (a.market,a.depth_market):m.update(connected=True,quote_ms=now)
        a.hourly.current=dict(end_ms=now,atr14_pct=1.1,chop14=35,er14=.4)
        src=[(now-i*60000,100,101,99,100) for i in range(3915,0,-1)]
        s.update_minutes(src)
        s.adaptive=s.hourly_median({now-i*s.HOUR:(101,99,100) for i in range(1,483)},now)
        assert all(s.ready(now).values()) and s.adaptive['median']==2
        assert all(v['value']==2 for v in s.multi.values())
        for f in a.frames.values():f.seed(src,now)
        result=await a.control_group('all','start')
        assert len(result['changed'])==276
        assert not (await a.control_group('study334','start'))['changed']
        assert (await a.control_group('study','start'))['selected']==276
        assert {m for m,e in a.engines.items() if e.enabled}==a.SELECTED
        assert not (await a.control_group('main','start'))['changed']
        state=await a.status()
        assert state['recommended_count']==276 and state['study_control_group']=='study'
        assert state['paper_only'] is True and sum(x['recommended'] for x in state['accounts'])==276
        print('PASS planned start: old Start All, group start and new client contract')

        for m in s.TESTS:
            e=a.engines[m]
            if isinstance(e,a.SessionPaper):
                for leg,sp in zip(e.legs,e.specs):assert leg.timeframe==sp.tf,(m,leg.timeframe,sp)
                for t in (now,now+9*s.HOUR):e.entry_leg(t)
        assert a.engines['v321_r29_opt27_352169'].legs[0].macd_periods==(6,18,3)
        for m,g in s.TESTS.items():
            ref=g.get('ref')
            if ref:
                assert a.engines[ref].initial_equity==a.engines[m].initial_equity,m
        m27=a.engines['v321_r29_opt27_352169']
        m29=a.engines['v321_r29_opt29_211789']
        a.hourly.current['atr14_pct']=.2
        assert m27.entry_leg(now) is not None and m29.entry_leg(now) is None
        a.hourly.current['atr14_pct']=.4
        assert m29.entry_leg(now) is not None
        a.hourly.current['atr14_pct']=2.
        assert m27.entry_leg(now) is None and m29.entry_leg(now) is None
        a.hourly.current['atr14_pct']=1.1
        assert m29.legs[0].levels(100,dict(stop=99,side=1))==(98.5,110.5)
        assert not set(s.SPEC['paused']) & a.SELECTED
        assert len(s.SPEC['paused'])==6
        for base,blocked in [('profit',-1),('always',1)]:
            x=a.engines['v321_r30_'+base].legs[0]
            assert x.timeframe==15 and x.cfg.rr==7
            assert x.pattern_filter=={v:'breakout' for v in (1,-1,2,-2,3,-3) if v!=blocked}
            from types import SimpleNamespace
            for code in (blocked,2,-2):
                frame=SimpleNamespace(bars=[[100,101,99,100]]*25,closed=(now,100,101,99,100),detector=lambda extended:(code,99,101))
                x.enabled=True
                x.close_bar(frame.bars[-1],True,frame)
                if code==blocked:assert x.watch is None
                else:assert x.watch and x.watch['entry_style']=='breakout'
            x.watch=None
        # Exercise all PD12 pairs without altering the accounts in the running test.
        targets={m:v for m,v in s.TESTS.items() if v.get('pd_pair')}
        assert len(targets)==10
        for m,v in targets.items():
            assert v['ref'] in a.SELECTED and m in a.SELECTED
            opt=v['legs'][0];tf=opt['leg']['tf']
            assert a.engines[v['ref']].timeframe==tf
            assert v['regime']['min']<=1.1
            for size in (6.,2.):
                engine=a.make_engine(m)
                engine.start()
                assert engine.entry_leg(now)==0
                leg=engine.legs[0]
                assert leg.cfg.risk_pct==opt['risk'] and leg.allowed_side==opt['leg']['side']
                bar=[100,100.1,99.9,100]
                frame=SimpleNamespace(bars=[bar]*100,closed=(now,*bar),bucket=now//(tf*60000),bar=bar,detector=lambda extended:(-1,99.9,100.1))
                engine.tick_all(now,100,now,{tf:frame})
                if opt['style']=='breakout':
                    assert engine.watch and not engine.pending
                    frame.closed=None
                    engine.tick_all(now+1,99.89,now+1,{tf:frame})
                assert engine.pending['entry_style']==opt['style']
                due=engine.pending['due']
                quote=lambda t:engine.quote_depth(t,[(99.89,size)],[(99.90,20)],t,1)
                assert quote(due-1) is None
                event=quote(due)
                if size==2:
                    assert event['event']=='entry_skipped' and not engine.position
                else:
                    assert event['event']=='entry' and .5<event['execution']['fill_fraction']<1
                    pos=engine.position
                    assert abs(pos['stop']-pos['entry']-.2*opt['mult'])<1e-6
                    assert abs(pos['entry']-pos['target']-.2*opt['mult']*opt['leg']['rr'])<1e-6
        print('PASS PD12: 10 accounts, trigger, delay, partial fill, rejection, SL/TP')
        # Exact selected MAIN 50B variants, independent from old controls.
        chosen={m:v for m,v in s.TESTS.items() if v.get('main50b_selected')}
        assert {t['number'] for t in chosen.values()}=={1,2,6,7,11,12,13,17,18,22,23,24,28,29,33}
        for m,v in chosen.items():
            assert v['ref'] in a.SELECTED and m in a.SELECTED
            opt=v['legs'][0];tf=opt['leg']['tf'];rr=opt['leg']['rr']
            control=a.engines[v['ref']]
            assert control.legs[0].original_first_codes==a.make_engine(m).legs[0].original_first_codes
            assert not getattr(control.legs[0],'cost_multiple',0)
            for direction in (1,-1):
                e=a.make_engine(m);e.start();leg=e._pull(0)
                assert e.timeframe==tf and e.entry_leg(now)==0 and not e.capital_plan
                assert leg.base_mode=='always_depth' and leg.experiment['trailing']
                assert leg.cfg.risk_pct==opt['risk'] and leg.cfg.buffer_pct==opt['buffer']
                assert leg.experiment['rr']==rr and leg.cost_multiple==opt['cost_multiple']
                assert e.cfg.max_drawdown_pct==10 and e.allowed_side==0
                bar=[100,101,99,100]
                def frame_for(code,alt):
                    return SimpleNamespace(bars=[bar]*25,closed=(now,*bar),bucket=now//(tf*60000),bar=bar,detector=lambda extended:(alt if extended else code,99,101))
                # Excluded extras never enter; original signal wins over extra.
                leg.close_bar(bar,True,frame_for(0,-9));assert leg.watch is None
                leg.close_bar(bar,True,frame_for(direction,(-4 if direction==1 else 4)))
                assert leg.watch['side']==direction and leg.watch['pattern_code']==direction
                leg.close_bar(bar,True,frame_for(0,4 if direction==1 else -4))
                assert leg.watch['side']==direction
                frame=frame_for(direction,0)
                e.tick_all(now,100,now,{tf:frame})
                assert e.watch and e.watch['entry_style']=='breakout' and not e.pending
                frame.closed=None
                price=101 if direction==1 else 99
                e.tick_all(now+1,price,now+1,{tf:frame})
                assert e.pending and e.pending['side']==direction
                due=e.pending['due']
                bid,ask=price-.001,price+.001
                stop=99*(1-opt['buffer']/100) if direction==1 else 101*(1+opt['buffer']/100)
                expected_qty=min(1000/(ask if direction==1 else bid),10*opt['risk']/abs((ask if direction==1 else bid)-stop))
                assert e.quote_depth(due-1,[(bid,100)],[(ask,100)],due-1,1) is None
                ev=e.quote_depth(due,[(bid,100)],[(ask,100)],due,1)
                assert ev['event']=='entry',(m,ev)
                pos=e.position
                assert abs(pos['stop']-stop)<1e-8
                assert abs(pos['target']-(pos['entry']+rr*(pos['entry']-stop)))<1e-8
                assert abs(pos['qty']-expected_qty)<1e-8
                # Always trailing tightens even if the candle closes at a loss.
                x=e._pull(0);c=[100,100.5,99.5,100]
                frame.closed=(now,*c);frame.bars=[c]*25
                x.close_bar(c,True,frame);e._push(x,0)
                assert e.position['stop']==(99.5 if direction==1 else 100.5)
                snap=e.state();assert snap['selection_number']==v['number']
                assert snap['risk_pct']==opt['risk'] and snap['min_tp_cost_multiple']==opt['cost_multiple']
                restored=a.make_engine(m);restored.restore_state(snap)
                assert restored.position==e.position and restored.legs[0].experiment['rr']==rr
                # Minimum TP gate rejects a synthetic tiny-distance entry even with full depth.
                rejected=a.make_engine(m);rejected.start()
                px=100.;gap=px*opt['cost_multiple']*.0064/100/rr/2
                rejected.pending=dict(kind='entry',side=direction,leg=0,due=now,signal_ms=now-300,
                                      signal_price=px,pattern='Test',pattern_code=direction,entry_style='breakout',
                                      stop=px-direction*gap)
                ev=rejected.quote_depth(now,[(px,100)],[(px,100)],now,1)
                assert ev['event']=='entry_skipped' and ev['rejection']['reason']=='min_tp_cost',(m,ev)
                assert rejected.position is None

        print('PASS 50B: 15 selected accounts, pattern priority, excluded patterns, long/short, risk, TP/SL, trailing, restore')
        pair=a.engines['v321_r29_pair5']
        assert {pair.entry_leg(now+i*s.HOUR) for i in range(24)}=={0,1}
        rng=random.Random(44)
        price=100;events=0
        for j in range(21):
            t=now+j*60000
            for z in range(3):
                ts=t+z*1400
                price+=rng.uniform(-1,1)
                for f in a.frames.values():f.tick(ts,price)
                snap=a.regimes.snapshot(ts)
                for e in a.engines.values():
                    a.set_regime(e,snap)
                    if isinstance(e,(a.MixedPaper,a.SessionPaper)):e.tick_all(ts,price,ts,a.frames)
                    else:e.tick(ts,price,ts,a.frames[e.timeframe])
                    e.mark(price-.001,price+.001,ts)
                    if e.pending:
                        ev=e.quote_depth(ts+400,[(price-.001,500)],[(price+.001,500)],ts+400,1) if a.uses_depth(e) else e.quote(ts+400,price-.001,price+.001,500,500,ts+400)
                        if ev:events+=1
        print('synthetic events',events)
        assert events>0
        mode=pair.mode
        with a.sqlite3.connect(a.DB_PATH) as connection:
            for profit in (4,-2,3):
                connection.execute("INSERT INTO trades(mode,payload) VALUES(?,?)",(mode,json.dumps(dict(run_started_ms=pair.run_started_ms if profit!=3 else -1,pattern="A",side=1,timeframe=5,pnl=profit,fill_fraction=.9))))
        row,=await a.patterns334(mode)
        assert (row['n'],row['wr'],row['pf'],row['net'],row['partial'])==(2,50,2,2,2)
        json.dumps(await a.status(),allow_nan=False)
        e=a.make_engine('v321_r29_trend_extended_short_onlytrail')
        e.start();e.current_regime='strong_bearish';e.bars=[[100,101,99,100]]*20
        e.pending=dict(kind='entry',side=-1,due=now,signal_ms=now-300,signal_id='check',pattern='short',signal_regime=e.current_regime,signal_price=100)
        assert e.quote(now,100,100.01,100,100,now)['event']=='entry'
        assert e.position['stop']==104
        e.mark(97,97.01,now+500);assert e.position['stop']<102
        e.mark(103,103.01,now+600);assert e.pending['kind']=='exit'
asyncio.run(check())
