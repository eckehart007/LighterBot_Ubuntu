"""Paper-only event-driven strategy. All prices are simulated, never sent to exchange."""
from dataclasses import dataclass, asdict
import numpy as np
from analytics import exit_attempt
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
CONTINUOUS_MODES = (*ORIGINAL_MODES, *(m+s for s in DIRECTION_SUFFIXES for m in ORIGINAL_MODES))
MODES = (*CONTINUOUS_MODES, *(m+USA_SUFFIX for m in CONTINUOUS_MODES))

def split_direction(mode):
    mode=strip_session(mode)
    for suffix, side in zip(DIRECTION_SUFFIXES, (1,-1)):
        if mode.endswith(suffix): return mode[:-len(suffix)],side
    return mode,0

class Paper:
    def __init__(self, mode, settings):
        self.mode=mode; self.original_mode,self.allowed_side=split_direction(mode); self.cfg=settings; self.balance=settings.capital; self.peak=self.balance; self.dd=0.; self.position=None; self.pending=None; self.watch=None; self.enabled=False; self.bars=[]; self.minute=None; self.bar=None; self.last=None; self.trades=0; self.wins=0; self.gp=0.; self.gl=0.; self.rejected=0; self.skip_first=True
        self.usa_only = mode.endswith(USA_SUFFIX)
        self.risk_halt = None
        self.micro_cost_samples = []
    @property
    def ladder_profile(self):
        return 1 if self.original_mode.endswith('_defensive_depth') else 2 if self.original_mode.endswith('_balanced_depth') else 3 if self.original_mode.endswith('_aggressive_depth') else 0
    @property
    def base_mode(self):
        return self.original_mode.replace('_defensive_depth','_depth').replace('_balanced_depth','_depth').replace('_aggressive_depth','_depth')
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
        return 'max_tr_atr5' if self.tr_hybrid else 'atr5'

    def restore_state(self, d):
        """Restore the last durable paper snapshot; never replay an old entry signal."""
        self.balance=d['balance']; self.position=d['position']; self.trades=d['trades']; self.wins=d['wins']
        self.gp=d['gp']; self.gl=d['gl']; self.dd=d['drawdown_pct']/100; self.peak=d['peak']; self.rejected=d['rejected']
        self.risk_halt=d.get('risk_halt')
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
    def close_bar(self, bar, allow_entry=True):
        self.bars.append(bar); self.bars=self.bars[-100:]; self.watch=None
        p=self.position
        if p and not self.ladder_profile and not self.pending and (self.base_mode.removesuffix('_depth')=='always' or ((self.base_mode.removesuffix('_depth')=='profit' or self.tr_scalping) and p['side']*(bar[3]-p['entry'])>=0)):
            p['stop']=max(p['stop'],bar[2]) if p['side']==1 else min(p['stop'],bar[1])
        if allow_entry and self.enabled and not p and not self.pending and len(self.bars)>=(6 if self.uses_atr5 else 3):
            detector = extended_pattern_at if self.base_mode in EXTENDED_MODES else pattern_at
            names = EXTENDED_NAMES if self.base_mode in EXTENDED_MODES else PATTERN_NAMES
            code,lo,hi=detector(np.asarray(self.bars,dtype=float),len(self.bars)-1)
            if code and (self.base_mode not in PROFITABLE_MODES or profitable_pattern_allowed(code)):
                s=1 if code>0 else -1
                if not self.allows_side(s): return
                self.watch={'side':s,'level':float(hi if s==1 else lo),'stop':float(lo*(1-self.cfg.buffer_pct/100) if s==1 else hi*(1+self.cfg.buffer_pct/100)),'pattern':names[int(code)]}
                if self.tr_scalping:
                    tr=float(true_range(bar[1],bar[2],self.bars[-2][3]))
                    entry_limit=float(tr_stop_distance(bar[1],bar[2],self.bars[-2][3]))
                    atr=float(atr5_at(np.asarray(self.bars,dtype=float),len(self.bars)-1)) if self.uses_atr5 else None
                    dist=entry_limit
                    if atr is not None:
                        dist=TR_STOP_MULT*atr
                        if self.tr_hybrid:
                            dist=max(entry_limit,dist)
                    if self.adaptive_micro:
                        dist=max(tr,atr)*self.micro_sl_mult
                    if dist<=0: self.watch=None
                    else:
                        self.watch.update(signal_tr=tr,stop_distance=dist,max_entry_adverse_price=entry_limit)
                        if self.uses_atr5: self.watch.update(signal_atr5=atr,stop_basis=self.stop_basis)
                        if self.adaptive_micro: self.watch.update(sl_multiplier=self.micro_sl_mult,sl_cost_mean_pct=self.micro_mean_cost_pct,sl_cost_samples=len(self.micro_cost_samples))

    def tick(self, ts, price, now):
        allowed=self.clear_outside_session(now)
        if self.usa_only and not entry_allowed(ts): allowed=False; self.watch=None
        minute=ts//60000
        if self.minute is not None and minute<self.minute: return None
        closed=None
        if self.minute!=minute:
            if self.minute is not None and minute==self.minute+1:
                if not self.skip_first:
                    closed=(self.minute*60000,*self.bar); self.close_bar(self.bar,allow_entry=allowed)
                self.skip_first=False
            elif self.minute is not None: self.gap()
            self.minute=minute; self.bar=[price]*4
        else:
            self.bar[1]=max(self.bar[1],price); self.bar[2]=min(self.bar[2],price); self.bar[3]=price
        self.last=price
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
            if not self.allows_side(w['side']):
                self.watch=None
                return closed
            if self.base_mode in CLOSE_MODES:
                # The first trade of the next minute confirms the preceding close.
                # Use its closed price as reference for the normal adverse-fill check.
                self.pending = dict(w, kind='entry', due=now+self.cfg.latency_ms,
                                    signal_price=self.bars[-1][3], signal_ms=now)
                self.pending.pop('level', None)
                self.watch = None
            elif w['side']*(price-w['level'])>=0:
                self.pending=dict(w,kind='entry',due=now+self.cfg.latency_ms,signal_price=price,signal_ms=now); self.watch=None
        return closed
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
        cfg=self.cfg; slip=cfg.extra_slip_pct/100; fee=cfg.fee_pct/100
        if q['kind']=='entry':
            s=q['side']
            if not self.allows_side(s) or (self.usa_only and not entry_allowed(quote_ms)):
                self.pending=None
                return None
            fill=ask*(1+slip) if s==1 else bid*(1-slip)
            if self.tr_scalping:
                r=q['stop_distance']; stop,target=tr_levels(fill,s,r,self.target_fraction)
                q=dict(q,stop=stop)
                if stop<=0 or target<=0: r=0.
            else:
                r=s*(fill-q['stop']); target=fill+s*cfg.rr*r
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
        fill=bid*(1-slip) if s==1 else ask*(1+slip); f=fill*size*fee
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
        s=p['side']; price=(bid if s==1 else ask)*(1-s*self.cfg.extra_slip_pct/100)
        # Include already realized partial exits and estimated closing fees on remaining size.
        pnl=(p.get('exit_gross',0.)-p.get('exit_fees',0.)-p['entry_fee']
             +s*p['qty']*(price-p['entry'])-p['qty']*price*self.cfg.fee_pct/100)
        self.observe_pnl(pnl,now)
    def mark(self,bid,ask,now=None):
        eq=self.equity(bid,ask); self.peak=max(self.peak,eq); self.dd=max(self.dd,1-eq/self.peak)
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
            self.promote_exit("max_drawdown",now,price)
    def equity(self,bid=None,ask=None):
        p=self.position
        if not p: return self.balance
        price=(bid if p['side']==1 else ask) or self.last or p['entry']; price*=1-p['side']*self.cfg.extra_slip_pct/100
        return self.balance+p['side']*p['qty']*(price-p['entry'])-p['qty']*price*self.cfg.fee_pct/100
    def state(self,bid=None,ask=None):
        return {'mode':self.mode,'session':session_of(self.mode),'original_mode':self.original_mode,'direction':{0:'both',1:'long',-1:'short'}[self.allowed_side],'risk_halt':self.risk_halt,'max_drawdown_pct':self.cfg.max_drawdown_pct,'enabled':self.enabled,'balance':self.balance,'equity':self.equity(bid,ask),'drawdown_pct':100*self.dd,'peak':self.peak,'trades':self.trades,'wins':self.wins,'gp':self.gp,'gl':self.gl,'profit_factor':self.gp/self.gl if self.gl else None,'position':self.position,'pending':self.pending,'watch':self.watch,'rejected':self.rejected,'warmup_bars':len(self.bars), **({'micro_cost_samples':self.micro_cost_samples.copy(),'micro_mean_cost_pct':self.micro_mean_cost_pct,'micro_sl_multiplier':self.micro_sl_mult} if self.adaptive_micro else {})}
