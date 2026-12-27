"""Paper-only event-driven strategy. All prices are simulated, never sent to exchange."""
from dataclasses import dataclass, asdict
import numpy as np
from analytics import exit_attempt
from research import NEW_MODES, TREND_MODES, RESTORED_MODES, ADAPTIVE, TIMEFRAMES, split_tf, mode_id, atr14
from session import USA_SUFFIX, strip_session, session_of, entry_allowed
from strategy import LADDER_TARGETS, LADDER_STOPS, LADDER_WEIGHTS, AGGRESSIVE_STOPS, AGGRESSIVE_LOCK_TRIGGER, AGGRESSIVE_LOCK_STOP, RUNNER_TRAIL, extended_pattern_at, profitable_pattern_allowed, EXTENDED_NAMES, pattern_at, PATTERN_NAMES, true_range, tr_stop_distance, tr_levels, tr_entry_allowed, atr5_at, TR_STOP_MULT, TR_TARGET_FRACTION, MICRO_TARGET_FRACTION, MICRO_COST_WINDOW, micro_stop_multiplier

@dataclass
class Settings:
    capital: float = 1000
    risk_pct: float = 2
    buffer_pct: float = .1
    rr: float = 7
    extra_slip_pct: float = 0  # additional per-side, beyond measured bid/ask
    fee_pct: float = 0
    latency_ms: int = 300
    max_quote_age_ms: int = 2000
    max_drawdown_pct: float = 10.0

CLOSE_PATTERN_DEPTH = 'pattern_close_hybrid_depth'
ALL_BREAKOUT_DEPTH = 'all_patterns_breakout_depth'
ALL_CLOSE_DEPTH = 'all_patterns_close_depth'
ALL_CLOSE_MICRO_DEPTH = 'all_patterns_close_micro_depth'
PROFITABLE_CLOSE_DEPTH = 'profitable_patterns_close_depth'
PROFITABLE_BREAKOUT_DEPTH = 'profitable_patterns_breakout_depth'
PROFITABLE_MODES = (PROFITABLE_BREAKOUT_DEPTH, PROFITABLE_CLOSE_DEPTH)
EXTENDED_MODES = (ALL_BREAKOUT_DEPTH, ALL_CLOSE_DEPTH, ALL_CLOSE_MICRO_DEPTH, *PROFITABLE_MODES)
CLOSE_MODES = (CLOSE_PATTERN_DEPTH, ALL_CLOSE_DEPTH, ALL_CLOSE_MICRO_DEPTH, PROFITABLE_CLOSE_DEPTH)
LADDER_BASES = ('tr_profit_depth','tr_hybrid_profit_depth','atr5_profit_depth', ALL_BREAKOUT_DEPTH, ALL_CLOSE_DEPTH, ALL_CLOSE_MICRO_DEPTH)
LADDER_MODES = tuple(base[:-6]+'_'+profile+'_depth' for base in LADDER_BASES for profile in ('defensive','balanced','aggressive'))


ORIGINAL_MODES = ('profit','always','profit_depth','always_depth','tr_profit','tr_profit_depth','tr_hybrid_profit','tr_hybrid_profit_depth','atr5_profit','atr5_profit_depth',CLOSE_PATTERN_DEPTH,*EXTENDED_MODES,*LADDER_MODES)
DIRECTION_SUFFIXES = ('_long_only','_short_only')
CONTINUOUS_MODES = (*ORIGINAL_MODES, *NEW_MODES)
MODES = tuple(mode_id(m,tf) for tf in TIMEFRAMES for m in (*CONTINUOUS_MODES,*TREND_MODES,*RESTORED_MODES))

def split_direction(mode):
    mode=strip_session(split_tf(mode)[0])
    for suffix, side in zip(DIRECTION_SUFFIXES, (1,-1)):
        if mode.endswith(suffix): return mode[:-len(suffix)],side
    return mode,0

class Paper:
    def __init__(self, mode, settings):
        self.mode=mode; self.original_mode,self.allowed_side=split_direction(mode); self.cfg=settings; self.balance=settings.capital; self.peak=self.balance; self.dd=0.; self.position=None; self.pending=None; self.watch=None; self.enabled=False; self.bars=[]; self.minute=None; self.bar=None; self.last=None; self.trades=0; self.wins=0; self.gp=0.; self.gl=0.; self.rejected=0; self.skip_first=True
        self.usa_only = session_of(mode)=="usa"
        self.research_mode,self.timeframe=split_tf(mode)
        self.parent_mode,self.regime_filter,self.pattern_filter=NEW_MODES.get(strip_session(self.research_mode),(self.original_mode,None,None))
        self.current_regime="unknown"; self.signal_event=None; self.experiment={"atr14_mult":None,"rr":None,"trailing":True,"trend_direction":False}
        self.run_started_ms=None
        self.risk_halt = None
        self.micro_cost_samples = []
        self.equity_stats = None
        self.stats_dirty = False
    @property
    def ladder_profile(self):
        return 1 if self.parent_mode.endswith('_defensive_depth') else 2 if self.parent_mode.endswith('_balanced_depth') else 3 if self.parent_mode.endswith('_aggressive_depth') else 0
    @property
    def base_mode(self):
        return self.parent_mode.replace('_defensive_depth','_depth').replace('_balanced_depth','_depth').replace('_aggressive_depth','_depth')
    @property
    def first_ladder_stage(self):
        return 1 if self.ladder_profile==3 else 0
    def ladder_stage_stop(self, stage):
        return (AGGRESSIVE_STOPS if self.ladder_profile==3 else LADDER_STOPS)[stage]
    def allows_side(self, side):
        return side in (1,-1) and (self.allowed_side==0 or side==self.allowed_side)
    def session_allows(self, now):
        return not self.usa_only or entry_allowed(now)
    def clear_outside_session(self, now):
        if not self.session_allows(now):
            self.watch=None
            if self.pending and self.pending['kind']=='entry': self.pending=None
            return False
        return True
    def ladder_stop(self, p, fraction):
        price=p['entry']*(1+p['side']*fraction)
        p['stop']=max(p['stop'],price) if p['side']==1 else min(p['stop'],price)
    def promote_exit(self, reason, now, price):
        if self.position is None: return
        if self.pending and self.pending.get('kind')=='exit' and 'ladder_stage' not in self.pending: return
        used=self.pending.get('depth_used',{}) if self.pending else {}
        self.pending=dict(kind='exit',reason=reason,due=now+self.cfg.latency_ms,signal_ms=now,signal_price=price,depth_used=used)
    @property
    def tr_scalping(self): return self.base_mode in ("tr_profit","tr_profit_depth","tr_hybrid_profit","tr_hybrid_profit_depth","atr5_profit","atr5_profit_depth",CLOSE_PATTERN_DEPTH, *EXTENDED_MODES)
    @property
    def tr_hybrid(self): return self.base_mode in ("tr_hybrid_profit","tr_hybrid_profit_depth",CLOSE_PATTERN_DEPTH, *EXTENDED_MODES)
    @property
    def uses_atr5(self):
        return self.tr_hybrid or self.base_mode.removesuffix('_depth') == 'atr5_profit'

    @property
    def target_fraction(self):
        if hasattr(self,"opt_target"):return self.opt_target
        return MICRO_TARGET_FRACTION if self.base_mode == ALL_CLOSE_MICRO_DEPTH else TR_TARGET_FRACTION

    @property
    def adaptive_micro(self):
        return self.base_mode == ALL_CLOSE_MICRO_DEPTH

    @property
    def micro_mean_cost_pct(self):
        return sum(self.micro_cost_samples)/len(self.micro_cost_samples) if self.micro_cost_samples else None

    @property
    def micro_sl_mult(self):
        return float(micro_stop_multiplier(self.micro_mean_cost_pct or 0.,len(self.micro_cost_samples)))

    def record_micro_cost(self, cost_pct):
        if self.adaptive_micro and np.isfinite(cost_pct) and cost_pct >= 0:
            self.micro_cost_samples = (self.micro_cost_samples+[float(cost_pct)])[-MICRO_COST_WINDOW:]

    @property
    def stop_basis(self):
        return 'atr'+str(self.experiment.get('atr_period',14)) if self.experiment['atr14_mult'] is not None else 'max_tr_atr5' if self.tr_hybrid else 'atr5'

    def restore_state(self, d):
        """Restore the last durable paper snapshot; never replay an old entry signal."""
        self.balance=d['balance']; self.position=d['position']; self.trades=d['trades']; self.wins=d['wins']
        self.gp=d['gp']; self.gl=d['gl']; self.dd=d['drawdown_pct']/100; self.peak=d['peak']; self.rejected=d['rejected']
        self.risk_halt=d.get('risk_halt')
        self.equity_stats=d.get('equity_stats')
        self.stats_dirty=False
        self.experiment.update(d.get('experiment',{}));self.run_started_ms=d.get('run_started_ms')
        # Old/missing flags fail closed; a drawdown halt always overrides a saved start.
        self.enabled=d.get('enabled') is True and self.risk_halt is None
        self.watch=None; self.bars=[]; self.minute=None; self.bar=None; self.last=None; self.skip_first=True
        pending=d.get('pending')
        self.pending=pending if self.position and pending and pending.get('kind')=='exit' else None
        if self.adaptive_micro:
            self.micro_cost_samples=[]
            for sample in d.get('micro_cost_samples',[]): self.record_micro_cost(sample)
        if self.position and not self.allows_side(self.position['side']):
            raise ValueError(f'Invalid restored position direction for {self.mode}')
        if self.position: self.interrupt_excursion()
        if self.pending: self.pending['due']=0 # only a fresh live quote may fill a restored exit
    def gap(self):
        self.interrupt_excursion()
        self.bars=[]; self.minute=None; self.bar=None; self.watch=None; self.skip_first=True
        if self.pending and self.pending['kind']=='entry': self.pending=None
        # Open positions survive a feed break; no fabricated fills.
    def start(self):
        if self.risk_halt is not None:
            raise ValueError("Account halted by drawdown protection")
        self.enabled=True; self.watch=None
    def stop(self):
        self.enabled=False; self.watch=None
        if self.pending and self.pending['kind']=='entry': self.pending=None
        # Existing positions remain managed until closed.
    def close_bar(self, bar, allow_entry=True, frame=None):
        self.bars=frame.bars if frame is not None else (self.bars+[bar])[-100:]; self.watch=None; self.signal_event=None
        p=self.position
        if p and self.experiment["trailing"] and not self.ladder_profile and not self.pending and (self.base_mode.removesuffix('_depth')=='always' or ((self.base_mode.removesuffix('_depth')=='profit' or self.tr_scalping) and p['side']*(bar[3]-p['entry'])>=0)):
            p['stop']=max(p['stop'],bar[2]) if p['side']==1 else min(p['stop'],bar[1])
        if self.enabled and len(self.bars)>=(6 if self.uses_atr5 else 3):
            detector = extended_pattern_at if self.base_mode in EXTENDED_MODES else pattern_at
            names = EXTENDED_NAMES if self.base_mode in EXTENDED_MODES else PATTERN_NAMES
            code,lo,hi=frame.detector(self.base_mode in EXTENDED_MODES) if frame is not None else detector(np.asarray(self.bars,dtype=float),len(self.bars)-1)
            # MAIN 50B shares the exact six-pattern baseline with MAIN 49.
            # Only consult the extended winner if no original signal exists.
            extra=getattr(self,'original_first_codes',())
            if not code and extra:
                alt,low,high=frame.detector(True) if frame is not None else extended_pattern_at(np.asarray(self.bars,dtype=float),len(self.bars)-1)
                if alt in extra:
                    code,lo,hi=alt,low,high
                    names=EXTENDED_NAMES
            if code:
                s=1 if code>0 else -1
                style="close" if self.base_mode in CLOSE_MODES else "breakout"
                reason=None
                if self.pattern_filter=="adaptive" and code not in ADAPTIVE.get(self.current_regime,()): reason="pattern_regime_filter"
                elif isinstance(self.pattern_filter,dict):
                    if code not in self.pattern_filter: reason="pattern_filter"
                    else: style=self.pattern_filter[code]
                elif self.base_mode in PROFITABLE_MODES and not profitable_pattern_allowed(code): reason="pattern_filter"
                if not self.allows_side(s): reason=reason or "direction_filter"
                if self.regime_filter and self.current_regime not in ((self.regime_filter,) if isinstance(self.regime_filter,str) else self.regime_filter): reason=reason or "regime_filter"
                if self.experiment["trend_direction"] and self.current_regime not in (("bullish","strong_bullish") if s==1 else ("bearish","strong_bearish")): reason=reason or "trend_direction_filter"
                if p: reason=reason or "position_open"
                if self.pending: reason=reason or "pending_order"
                if not allow_entry: reason=reason or "entry_not_allowed"
                self.signal_event=dict(event="signal",pattern=names[int(code)],pattern_code=int(code),side="long" if s==1 else "short",entry_style=style,regime=self.current_regime,timeframe=self.timeframe,close_price=bar[3],level=float(hi if s==1 else lo),reason=reason or "watch_created")
                self.watch={'side':s,'level':float(hi if s==1 else lo),'stop':float(lo*(1-self.cfg.buffer_pct/100) if s==1 else hi*(1+self.cfg.buffer_pct/100)),'pattern':names[int(code)],'entry_style':style,'pattern_code':int(code)}
                if self.tr_scalping:
                    tr=float(true_range(bar[1],bar[2],self.bars[-2][3]))
                    entry_limit=float(tr_stop_distance(bar[1],bar[2],self.bars[-2][3]))
                    atr=(frame.atr(5) if frame is not None else float(atr5_at(np.asarray(self.bars,dtype=float),len(self.bars)-1))) if self.uses_atr5 else None
                    dist=entry_limit
                    if atr is not None:
                        dist=TR_STOP_MULT*atr
                        if self.tr_hybrid:
                            dist=max(entry_limit,dist)
                    if self.adaptive_micro:
                        dist=max(tr,atr)*self.micro_sl_mult
                    if dist<=0: self.watch=None; self.signal_event["reason"]="invalid_stop"
                    else:
                        self.watch.update(signal_tr=tr,stop_distance=dist,max_entry_adverse_price=entry_limit)
                        if self.uses_atr5: self.watch.update(signal_atr5=atr,stop_basis=self.stop_basis)
                        if self.adaptive_micro: self.watch.update(sl_multiplier=self.micro_sl_mult,sl_cost_mean_pct=self.micro_mean_cost_pct,sl_cost_samples=len(self.micro_cost_samples))

                if self.watch and self.experiment['atr14_mult'] is not None:
                    from research import wilder
                    n=self.experiment.get('atr_period')
                    a=wilder(self.bars[-100:],n) if n else (frame.atr(14) if frame is not None else atr14(self.bars))
                    if a is None or a<=0:
                        self.watch=None;self.signal_event['reason']='atr14_warmup'
                    else:
                        self.watch.update(stop_distance=a*self.experiment['atr14_mult'],signal_atr14=a)
                if self.watch and 'stop_distance' in self.watch and self.experiment['atr14_mult'] is None:
                    self.watch['stop_distance']*=getattr(self,'stop_scale',1.)
                if frame is not None and frame.closed:
                    signal_id=f'{self.mode}:{frame.closed[0]}'
                    self.signal_event['signal_id']=signal_id
                    if self.watch:self.watch['signal_id']=signal_id
                if self.watch:self.signal_event.update(candidate=dict(self.watch))
                if reason:self.watch=None
                self.signal_event.update(experiment=dict(self.experiment))

    def permits_entry(self, side, code=None):
        if self.pattern_filter=="adaptive" and code is not None and code not in ADAPTIVE.get(self.current_regime,()):return False
        if self.regime_filter and self.current_regime not in ((self.regime_filter,) if isinstance(self.regime_filter,str) else self.regime_filter):return False
        if self.experiment['trend_direction'] and self.current_regime not in (('bullish','strong_bullish') if side==1 else ('bearish','strong_bearish')):return False
        return True
    def levels(self, fill, q):
        side=q['side']; dist=q.get('stop_distance')
        if self.tr_scalping or self.experiment['atr14_mult'] is not None:
            target_fraction=self.target_fraction if self.tr_scalping else dist*self.cfg.rr/fill
            if self.experiment['rr'] is not None: target_fraction=dist*self.experiment['rr']/fill
            return tr_levels(fill,side,dist,target_fraction)
        stop=q['stop']
        if hasattr(self,'stop_scale'):stop=fill+(stop-fill)*self.stop_scale
        rr=self.experiment['rr'] or self.cfg.rr
        return stop,fill+side*rr*side*(fill-stop)

    def _local_candle(self, ts, price, allowed):
        minute=ts//(self.timeframe*60000)
        if self.minute is not None and minute<self.minute:return None
        closed=None
        if self.minute!=minute:
            if self.minute is not None and minute==self.minute+1:
                if not self.skip_first:
                    closed=(self.minute*self.timeframe*60000,*self.bar); self.close_bar(self.bar,allow_entry=allowed)
                self.skip_first=False
            elif self.minute is not None:self.gap()
            self.minute=minute;self.bar=[price]*4
        else:
            self.bar[1]=max(self.bar[1],price);self.bar[2]=min(self.bar[2],price);self.bar[3]=price
        return closed

    def tick(self, ts, price, now, frame=None):
        allowed=self.clear_outside_session(now)
        if not self.session_allows(ts): allowed=False; self.watch=None
        self.signal_event=None
        if frame is None and self.minute is not None and ts//(self.timeframe*60000)<self.minute:return None
        if frame is not None:
            closed=frame.closed; self.bars=frame.bars
            if closed:self.close_bar(list(closed[1:]),allow_entry=allowed,frame=frame)
            elif not frame.bars:self.watch=None
            self.minute=frame.bucket; self.bar=frame.bar
        else:
            closed=self._local_candle(ts,price,allowed)
        self.last=price
        # All exits and breakout triggers still run on each tick, not on bar close.
        if self.position and self.ladder_profile:
            p=self.position; s=p['side']; stage=p['ladder_stage']
            if s*(price-p['stop'])<=0:
                self.promote_exit('stop',now,price)
            else:
                # Independent price lock; also applies while a partial TP is pending.
                if self.ladder_profile==3 and s*(price-p['entry']*(1+s*AGGRESSIVE_LOCK_TRIGGER))>=0:
                    self.ladder_stop(p,AGGRESSIVE_LOCK_STOP)
            if not self.pending and s*(price-p['stop'])>0:
                if stage==5:
                    p['ladder_peak']=max(p.get('ladder_peak',.002),s*(price/p['entry']-1))
                    self.ladder_stop(p,p['ladder_peak']-RUNNER_TRAIL)
                elif s*(price-p['entry']*(1+s*LADDER_TARGETS[stage]))>=0:
                    self.pending=dict(kind='exit',due=now+self.cfg.latency_ms,reason='tp'+str(stage+1),signal_price=price,signal_ms=now,ladder_stage=stage,ladder_remaining=p['initial_qty']*LADDER_WEIGHTS[self.ladder_profile-1,stage])
        elif self.position and not self.pending:
            p=self.position; s=p['side']
            reason='stop' if s*(price-p['stop'])<=0 else 'target' if s*(price-p['target'])>=0 else None
            if reason: self.pending={'kind':'exit','due':now+self.cfg.latency_ms,'reason':reason,'signal_price':price,'signal_ms':now}
        elif allowed and self.enabled and self.watch and not self.pending:
            w=self.watch
            if not self.allows_side(w['side']) or not self.permits_entry(w['side'],w.get('pattern_code')):
                self.watch=None
                return closed
            if w.get("entry_style", "close" if self.base_mode in CLOSE_MODES else "breakout")=="close":
                # The first trade of the next minute confirms the preceding close.
                # Use its closed price as reference for the normal adverse-fill check.
                self.pending = dict(w, kind='entry', due=now+self.cfg.latency_ms,
                                    signal_price=self.bars[-1][3], signal_ms=now)
                self.pending.pop('level', None)
                self.watch = None
            elif w['side']*(price-w['level'])>=0:
                self.pending=dict(w,kind='entry',due=now+self.cfg.latency_ms,signal_price=price,signal_ms=now); self.watch=None
        return closed
    @property
    def effective_slip_pct(self): return self.cfg.extra_slip_pct

    def execution_price(self,bid,ask,action):
        # BUY=+1, SELL=-1. Existing extra slip and fee remain when larger.
        touch=ask if action==1 else bid
        fill=touch*(1+action*self.effective_slip_pct/100)
        floor=getattr(self,'cost_floor_pct',0)/100
        if floor:
            mid=(bid+ask)/2;fee=self.cfg.fee_pct/100
            bound=mid*(1+action*floor)/(1+action*fee)
            fill=max(fill,bound) if action==1 else min(fill,bound)
        return fill

    def quote(self, now, bid, ask, bid_size, ask_size, quote_ms):
        """Use a post-latency quote, not the pre-trigger quote. Top-level size only.
        An entry exceeding displayed size is skipped; an exit waits for adequate size.
        This is deliberately not a full depth or partial-fill matching engine.
        """
        self.clear_outside_session(now)
        if not (0<bid<=ask and 0<=now-quote_ms<=self.cfg.max_quote_age_ms): return None
        self.mark(bid,ask,now)
        q=self.pending
        if not q or now<q['due'] or quote_ms<q['due']: return None
        cfg=self.cfg; slip=self.effective_slip_pct/100; fee=cfg.fee_pct/100
        if q['kind']=='entry':
            s=q['side']
            if not self.allows_side(s) or not self.permits_entry(s,q.get('pattern_code')) or not self.session_allows(quote_ms):
                self.pending=None
                self.rejected+=1
                return {'event':'entry_skipped','rejection':dict(mode=self.mode,reason='entry_filter_changed',reasons=['entry_filter_changed'],rejected_ms=now,signal_ms=q.get('signal_ms'),pattern=q.get('pattern'),signal_id=q.get('signal_id'),side='long' if s==1 else 'short')}
            fill=self.execution_price(bid,ask,s)
            stop,target=self.levels(fill,q);q=dict(q,stop=stop);r=s*(fill-stop)
            if stop<=0 or target<=0:r=0.
            size=min(self.balance/(fill*(1+fee)),self.balance*cfg.risk_pct/100/r) if r>0 and self.balance>0 else 0
            self.pending=None
            available_size=ask_size if s==1 else bid_size
            adverse=s*(fill-q['signal_price'])
            max_adverse=q.get('max_entry_adverse_price',q['stop_distance']) if self.tr_scalping else None
            excessive=self.tr_scalping and not tr_entry_allowed(fill,s,q['signal_price'],max_adverse)
            if not self.enabled or size<=0 or size>available_size or excessive:
                self.rejected+=1
                reasons=[]
                if not self.enabled: reasons.append('strategy_disabled')
                if excessive: reasons.append('entry_slippage_limit')
                if size<=0:
                    if self.balance<=0: reasons.append('no_capital')
                    if r<=0: reasons.append('stop_crossed')
                    if not reasons or reasons==['strategy_disabled']: reasons.append('invalid_size')
                if size>available_size: reasons.append('insufficient_top_level_size')
                return {'event':'entry_skipped','rejection':{
                    'mode':self.mode,'reason':reasons[0],'reasons':reasons,
                    'rejected_ms':now,'signal_ms':q['signal_ms'],'due_ms':q['due'],
                    'quote_ms':quote_ms,'delay_ms':now-q['signal_ms'],
                    'configured_latency_ms':cfg.latency_ms,'quote_age_ms':now-quote_ms,
                    'side':'long' if s==1 else 'short','pattern':q['pattern'],
                    'signal_price':q['signal_price'],'breakout_level':q.get('level'),
                    'stop':q['stop'],'candidate_fill':fill,'risk_per_btc':r,
                    'signal_tr':q.get('signal_tr'),'signal_atr5':q.get('signal_atr5'),'entry_adverse_price':adverse,'max_entry_adverse_price':max_adverse,
                    'requested_qty_btc':size,'available_qty_btc':available_size,
                    'requested_notional_usdc':size*fill,'available_notional_usdc':available_size*(ask if s==1 else bid),
                    'bid':bid,'ask':ask,'bid_size_btc':bid_size,'ask_size_btc':ask_size,
                    'spread_pct':100*(ask-bid)/((ask+bid)/2),
                    'balance_usdc':self.balance,'rejected_count':self.rejected}}
            f=size*fill*fee; self.balance-=f
            self.position={'side':s,'entry':fill,'qty':size,'stop':q['stop'],'target':target,'entry_fee':f,'entry_ms':now,'pattern':q['pattern'],'entry_signal':q['signal_price'],'entry_delay_ms':now-q['signal_ms']}
            if self.tr_scalping: self.position.update(signal_tr=q['signal_tr'],stop_distance=q['stop_distance'],initial_stop=q['stop'],entry_adverse_price=adverse,max_entry_adverse_price=max_adverse)
            if self.uses_atr5: self.position.update(signal_atr5=q.get('signal_atr5'),stop_basis=self.stop_basis)
            self.position.update(entry_style=q.get('entry_style'),timeframe=self.timeframe,run_started_ms=self.run_started_ms,experiment=dict(self.experiment),signal_atr14=q.get('signal_atr14'),signal_id=q.get('signal_id'))
            if self.experiment['atr14_mult'] is not None:self.position.update(stop_basis='atr14',stop_distance=q['stop_distance'],initial_stop=q['stop'])
            self.init_excursion(now)
            self.mark(bid,ask,now)
            return {'event':'entry'}
        p=self.position
        if p is None: self.pending=None; return None
        s=p['side']; size=p['qty']
        available=bid_size if s==1 else ask_size
        if size>available:
            exit_attempt(p,q,now,bid,ask,quote_ms,size,available,0,reason='insufficient_top_level_size')
            return None
        fill=self.execution_price(bid,ask,-s); f=fill*size*fee
        execution=exit_attempt(p,q,now,bid,ask,quote_ms,size,available,size,fill)
        pnl=s*size*(fill-p['entry'])-f-p['entry_fee']; self.balance+=pnl+p['entry_fee']; self.trades+=1
        if pnl>0: self.wins+=1; self.gp+=pnl
        else: self.gl-=pnl
        self.observe_pnl(pnl,now)
        record=dict(p,giveback_usdc=p['mfe_usdc']-pnl,exit=fill,exit_ms=now,exit_signal=q['signal_price'],exit_delay_ms=now-q['signal_ms'],reason=q['reason'],pnl=pnl,exit_fee=f,balance=self.balance,mode=self.mode)
        self.position=None; self.pending=None; self.mark(bid,ask,now)
        return {'event':'exit','trade':record,'execution':execution}
    def init_excursion(self,now,interrupted=False):
        """Zero anchored extrema of estimated net P&L, at observed executable-side quotes.
        Best bid/ask marks are not guarantees of liquidity or future fills.
        """
        p=self.position
        if p is None or 'mfe_usdc' in p: return
        p.update(mfe_usdc=0.,mae_usdc=0.,mfe_ms=now,mae_ms=now,
                 mfe_mae_observed_from_ms=now,mfe_mae_interrupted=interrupted,
                 mfe_pct=0.,mae_pct=0.)
    def interrupt_excursion(self):
        if self.position is not None:
            self.position['mfe_mae_interrupted']=True
    def observe_pnl(self,pnl,now):
        p=self.position
        if p is None: return
        if 'mfe_usdc' not in p: self.init_excursion(now,interrupted=True)
        notional=p['entry']*p.get('initial_qty',p['qty'])
        if pnl>p['mfe_usdc']:
            p['mfe_usdc']=pnl; p['mfe_ms']=now
            p['mfe_pct']=100*pnl/notional if notional else 0.
        if pnl<p['mae_usdc']:
            p['mae_usdc']=pnl; p['mae_ms']=now
            p['mae_pct']=100*pnl/notional if notional else 0.
    def observe_excursion(self,bid,ask,now):
        p=self.position
        if p is None: return
        s=p['side']; price=self.execution_price(bid,ask,-s)
        # Include already realized partial exits and estimated closing fees on remaining size.
        pnl=(p.get('exit_gross',0.)-p.get('exit_fees',0.)-p['entry_fee']
             +s*p['qty']*(price-p['entry'])-p['qty']*price*self.cfg.fee_pct/100)
        self.observe_pnl(pnl,now)
    @property
    def initial_equity(self): return self.cfg.capital
    def entry_capital(self): return self.balance
    def observe_equity_stats(self,eq,now,previous_peak=None):
        if now is None or self.run_started_ms is None: return
        x=self.equity_stats
        if x is None:
            x=self.equity_stats=dict(observed_from_ms=now,baseline=self.initial_equity,min_equity=eq,max_equity=eq,before={str(t):dict(min_equity=eq,hit_ms=None) for t in (.25,.5,1.,2.)})
            # If the legacy account already reached a threshold, its historic minimum is unknown.
            for k,r in x['before'].items():
                r['prior_hit']=previous_peak is not None and previous_peak>=x['baseline']*(1+float(k)/100)
                if r['prior_hit']:r['min_equity']=None
            self.stats_dirty=True
        if eq<x['min_equity'] or eq>x['max_equity']:
            x['min_equity']=min(eq,x['min_equity']);x['max_equity']=max(eq,x['max_equity']);self.stats_dirty=True
        for k,r in x['before'].items():
            if r['hit_ms'] is None and not r.get('prior_hit'):
                if eq<r['min_equity']:r['min_equity']=eq;self.stats_dirty=True
                if eq>=x['baseline']*(1+float(k)/100):r['hit_ms']=now;self.stats_dirty=True
    def mark(self,bid,ask,now=None):
        eq=self.equity(bid,ask); old=(self.peak,self.dd); self.peak=max(self.peak,eq); self.dd=max(self.dd,1-eq/self.peak)
        self.stats_dirty |= old!=(self.peak,self.dd)
        self.observe_equity_stats(eq,now,old[0])
        if now is None:
            return
        self.observe_excursion(bid,ask,now)
        floor = self.peak * (1 - self.cfg.max_drawdown_pct / 100)
        if self.risk_halt is None and eq <= floor:
            self.risk_halt = dict(reason="max_drawdown", timestamp_ms=now,
                                  equity=eq, peak=self.peak, floor=floor)
            self.stop()
        if self.risk_halt is not None and self.position and (not self.pending or "ladder_stage" in self.pending):
            price = bid if self.position["side"] == 1 else ask
            self.promote_exit(self.risk_halt.get("reason","max_drawdown"),now,price)
    def equity(self,bid=None,ask=None):
        p=self.position
        if not p: return self.balance
        price=self.execution_price(bid,ask,-p['side']) if bid and ask and 0<bid<=ask else ((bid if p['side']==1 else ask) or self.last or p['entry'])*(1-p['side']*self.effective_slip_pct/100)
        return self.balance+p['side']*p['qty']*(price-p['entry'])-p['qty']*price*self.cfg.fee_pct/100
    def state(self,bid=None,ask=None):
        return {'initial_equity':self.initial_equity,'min_pct':100*(self.equity_stats['min_equity']/self.initial_equity-1) if self.equity_stats else None,'peak_pct':100*(self.peak/self.initial_equity-1),'equity_stats':self.equity_stats,'mode':self.mode,'session':session_of(self.mode),'original_mode':self.original_mode,'timeframe':self.timeframe,'run_started_ms':self.run_started_ms,'experiment':dict(self.experiment),'regime_filter':self.regime_filter,'direction':{0:'both',1:'long',-1:'short'}[self.allowed_side],'risk_halt':self.risk_halt,'max_drawdown_pct':self.cfg.max_drawdown_pct,'enabled':self.enabled,'balance':self.balance,'equity':self.equity(bid,ask),'drawdown_pct':100*self.dd,'peak':self.peak,'trades':self.trades,'wins':self.wins,'gp':self.gp,'gl':self.gl,'profit_factor':self.gp/self.gl if self.gl else None,'position':self.position,'pending':self.pending,'watch':self.watch,'rejected':self.rejected,'warmup_bars':len(self.bars), **({'micro_cost_samples':self.micro_cost_samples.copy(),'micro_mean_cost_pct':self.micro_mean_cost_pct,'micro_sl_multiplier':self.micro_sl_mult} if self.adaptive_micro else {})}


class TrendPaper(Paper):
    """Directional regime onset/exit, no pattern or fixed price SL/TP. 1x notional.
    Uses the shared completed-bar MA20/50/100 for its own timeframe. No lookahead.
    An already-running trend at startup is a baseline, not a fresh entry.
    """
    def __init__(self, mode, settings):
        super().__init__(mode, settings)
        self.trend_style,self.allowed_side,self.variant_slip_pct=TREND_MODES[strip_session(self.research_mode)]
        self.previous_regime=None
        self.deferred=None
        self.experiment['trailing']=False

    @property
    def effective_slip_pct(self): return self.cfg.extra_slip_pct+self.variant_slip_pct

    def mark(self,bid,ask,now=None):
        super().mark(bid,ask,now)
        if getattr(self,'guard',None) and now is not None and self.position and bid and ask:
            from study335 import protect
            protect(self,now,bid if self.position['side']==1 else ask)

    @property
    def regime_key(self): return f'{self.timeframe}m_ma'

    def signal_side(self, regime):
        if regime=='strong_bullish' or (self.trend_style=='early' and regime=='bullish'): return 1
        if regime=='strong_bearish' or (self.trend_style=='early' and regime=='bearish'): return -1
        return 0

    @staticmethod
    def hold_side(regime):
        return 1 if regime in ('bullish','strong_bullish') else -1 if regime in ('bearish','strong_bearish') else 0

    def restore_state(self,d):
        super().restore_state(d)
        self.previous_regime=None;self.deferred=None
        self.experiment={'atr14_mult':None,'rr':None,'trailing':False,'trend_direction':False}

    def gap(self):
        super().gap();self.previous_regime=None;self.deferred=None

    def stop(self):
        super().stop();self.deferred=None

    def close_bar(self,bar,allow_entry=True,frame=None):
        # Never route a trend mode through the inherited candlestick logic.
        self.bars=frame.bars if frame is not None else (self.bars+[bar])[-100:]

    def _candidate(self,s,now,price):
        return dict(kind='entry',side=s,due=now+self.cfg.latency_ms,signal_ms=now,
                    signal_price=price,pattern='Trend '+self.trend_style.title(),entry_style='trend',
                    signal_regime=self.current_regime,signal_id=f'{self.mode}:trend:{now}')

    def _manage(self,now,price):
        side=self.signal_side(self.current_regime)
        if self.deferred and (not self.enabled or side!=self.deferred['side'] or now>self.deferred['due']+self.cfg.max_quote_age_ms):self.deferred=None
        if self.position and self.hold_side(self.current_regime)!=self.position['side']:
            self.promote_exit('trend_end',now,price)

    def tick(self,ts,price,now,frame=None):
        self.signal_event=None;self.last=price
        if frame is not None:
            self.bars=frame.bars;self.minute=frame.bucket;self.bar=frame.bar
            closed=frame.closed
        else:closed=None
        self._manage(now,price)
        old=self.previous_regime;reg=self.current_regime;self.previous_regime=reg
        side=self.signal_side(reg)
        if old is None or not side or side==self.signal_side(old) or not self.enabled:return closed
        q=self._candidate(side,now,price)
        reason='candidate'
        if not self.allows_side(side):reason='direction_filter'
        elif self.risk_halt:reason='risk_halt'
        elif self.position:
            if self.position['side']!=side and self.pending and self.pending['kind']=='exit':
                self.deferred=q;reason='reversal_queued'
            else:reason='position_open'
        elif self.pending:
            if self.pending['kind']=='entry' and self.pending['side']!=side:
                self.pending=q;reason='candidate'
            else:reason='pending_order'
        else:self.pending=q
        self.signal_event=dict(event='signal',reason=reason,pattern=q['pattern'],side=side,
                               regime=reg,entry_style='trend',timeframe=self.timeframe,
                               signal_id=q['signal_id'],candidate=dict(q),experiment=dict(self.experiment))
        return closed

    def quote(self,now,bid,ask,bid_size,ask_size,quote_ms):
        if not (0<bid<=ask and 0<=now-quote_ms<=self.cfg.max_quote_age_ms):return None
        self._manage(now,(bid+ask)/2)
        self.mark(bid,ask,now)
        q=self.pending
        if not q:return None
        if q['kind']=='exit':
            event=super().quote(now,bid,ask,bid_size,ask_size,quote_ms)
            if event and event['event']=='exit':
                event['trade']['trend_exit_regime']=self.current_regime
                if self.deferred and self.enabled and not self.risk_halt and self.signal_side(self.current_regime)==self.deferred['side']:
                    self.pending=dict(self.deferred,due=now+self.cfg.latency_ms)
                self.deferred=None
            return event
        s=q['side']
        guard=getattr(self,'guard',None)
        dist=2*(atr14(self.bars[-15:] if hasattr(self,"slope_scale") else self.bars[-100:]) or 0.) if guard else 0
        reason=None
        if guard and dist<=0:reason='atr_warmup'
        elif not self.enabled or self.risk_halt:reason='strategy_disabled'
        elif self.signal_side(self.current_regime)!=s or not self.allows_side(s):reason='entry_filter_changed'
        elif now>q['due']+self.cfg.max_quote_age_ms:reason='quote_timeout'
        elif now<q['due'] or quote_ms<q['due']:return None
        slip=self.effective_slip_pct/100;fee=self.cfg.fee_pct/100
        fill=self.execution_price(bid,ask,s)
        qty=self.balance/(fill*(1+fee)) if fill>0 and self.balance>0 else 0.
        if reason is None:
            if qty<=0:reason='no_capital'
            elif qty>(ask_size if s==1 else bid_size):reason='insufficient_top_level_size'
        self.pending=None
        if reason:
            self.rejected+=1
            return dict(event='entry_skipped',rejection=dict(mode=self.mode,reason=reason,reasons=[reason],rejected_ms=now,signal_ms=q['signal_ms'],signal_id=q['signal_id'],pattern=q['pattern'],side='long' if s==1 else 'short',timeframe=self.timeframe,trend_signal_regime=q['signal_regime'],extra_slippage_pct=self.effective_slip_pct))
        f=qty*fill*fee;self.balance-=f
        self.position=dict(side=s,entry=fill,qty=qty,stop=None,target=None,entry_fee=f,entry_ms=now,pattern=q['pattern'],entry_signal=q['signal_price'],entry_delay_ms=now-q['signal_ms'],entry_style='trend',timeframe=self.timeframe,run_started_ms=self.run_started_ms,signal_id=q['signal_id'],trend_signal_regime=q['signal_regime'],trend_entry_regime=self.current_regime,trend_model=self.regime_key,extra_slippage_pct=self.effective_slip_pct)
        if guard:self.position.update(stop=fill-s*dist,initial_stop=fill-s*dist,guard_distance=dist)
        self.init_excursion(now);self.mark(bid,ask,now)
        return dict(event='entry')

    def state(self,bid=None,ask=None):
        return dict(super().state(bid,ask),trend_style=self.trend_style,trend_model=self.regime_key,trend_regime=self.current_regime,variant_slippage_pct=self.variant_slip_pct,effective_slippage_pct=self.effective_slip_pct,position_sizing='1x_notional',exit_model='trend_end_or_bot_stop')
