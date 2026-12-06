"""Paper-only event-driven strategy. All prices are simulated, never sent to exchange."""
from dataclasses import dataclass, asdict
import numpy as np
from strategy import pattern_at, PATTERN_NAMES, true_range, tr_stop_distance, tr_levels, tr_entry_allowed, atr5_at, TR_STOP_MULT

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

class Paper:
    def __init__(self, mode, settings):
        self.mode=mode; self.cfg=settings; self.balance=settings.capital; self.peak=self.balance; self.dd=0.; self.position=None; self.pending=None; self.watch=None; self.enabled=False; self.bars=[]; self.minute=None; self.bar=None; self.last=None; self.trades=0; self.wins=0; self.gp=0.; self.gl=0.; self.rejected=0; self.skip_first=True
    @property
    def tr_scalping(self): return self.mode in ("tr_profit","tr_profit_depth","tr_hybrid_profit","tr_hybrid_profit_depth")
    @property
    def tr_hybrid(self): return self.mode in ("tr_hybrid_profit","tr_hybrid_profit_depth")
    def gap(self):
        self.interrupt_excursion()
        self.bars=[]; self.minute=None; self.bar=None; self.watch=None; self.skip_first=True
        if self.pending and self.pending['kind']=='entry': self.pending=None
        # Open positions survive a feed break; no fabricated fills.
    def start(self):
        self.enabled=True; self.watch=None
    def stop(self):
        self.enabled=False; self.watch=None
        if self.pending and self.pending['kind']=='entry': self.pending=None
        # Existing positions remain managed until closed.
    def close_bar(self, bar):
        self.bars.append(bar); self.bars=self.bars[-100:]; self.watch=None
        p=self.position
        if p and not self.pending and (self.mode.removesuffix('_depth')=='always' or ((self.mode.removesuffix('_depth')=='profit' or self.tr_scalping) and p['side']*(bar[3]-p['entry'])>=0)):
            p['stop']=max(p['stop'],bar[2]) if p['side']==1 else min(p['stop'],bar[1])
        if self.enabled and not p and not self.pending and len(self.bars)>=(6 if self.tr_hybrid else 3):
            code,lo,hi=pattern_at(np.asarray(self.bars,dtype=float),len(self.bars)-1)
            if code:
                s=1 if code>0 else -1
                self.watch={'side':s,'level':float(hi if s==1 else lo),'stop':float(lo*(1-self.cfg.buffer_pct/100) if s==1 else hi*(1+self.cfg.buffer_pct/100)),'pattern':PATTERN_NAMES[int(code)]}
                if self.tr_scalping:
                    tr=float(true_range(bar[1],bar[2],self.bars[-2][3]))
                    entry_limit=float(tr_stop_distance(bar[1],bar[2],self.bars[-2][3]))
                    atr=float(atr5_at(np.asarray(self.bars,dtype=float),len(self.bars)-1)) if self.tr_hybrid else None
                    dist=max(entry_limit,TR_STOP_MULT*atr) if self.tr_hybrid else entry_limit
                    if dist<=0: self.watch=None
                    else:
                        self.watch.update(signal_tr=tr,stop_distance=dist,max_entry_adverse_price=entry_limit)
                        if self.tr_hybrid: self.watch.update(signal_atr5=atr,stop_basis="max_tr_atr5")

    def tick(self, ts, price, now):
        minute=ts//60000
        if self.minute is not None and minute<self.minute: return None
        closed=None
        if self.minute!=minute:
            if self.minute is not None and minute==self.minute+1:
                if not self.skip_first:
                    closed=(self.minute*60000,*self.bar); self.close_bar(self.bar)
                self.skip_first=False
            elif self.minute is not None: self.gap()
            self.minute=minute; self.bar=[price]*4
        else:
            self.bar[1]=max(self.bar[1],price); self.bar[2]=min(self.bar[2],price); self.bar[3]=price
        self.last=price
        if self.position and not self.pending:
            p=self.position; s=p['side']
            reason='stop' if s*(price-p['stop'])<=0 else 'target' if s*(price-p['target'])>=0 else None
            if reason: self.pending={'kind':'exit','due':now+self.cfg.latency_ms,'reason':reason,'signal_price':price,'signal_ms':now}
        elif self.enabled and self.watch and not self.pending:
            w=self.watch
            if w['side']*(price-w['level'])>=0:
                self.pending=dict(w,kind='entry',due=now+self.cfg.latency_ms,signal_price=price,signal_ms=now); self.watch=None
        return closed
    def quote(self, now, bid, ask, bid_size, ask_size, quote_ms):
        """Use a post-latency quote, not the pre-trigger quote. Top-level size only.
        An entry exceeding displayed size is skipped; an exit waits for adequate size.
        This is deliberately not a full depth or partial-fill matching engine.
        """
        if not (0<bid<=ask and 0<=now-quote_ms<=self.cfg.max_quote_age_ms): return None
        self.mark(bid,ask,now)
        q=self.pending
        if not q or now<q['due'] or quote_ms<q['due']: return None
        cfg=self.cfg; slip=cfg.extra_slip_pct/100; fee=cfg.fee_pct/100
        if q['kind']=='entry':
            s=q['side']; fill=ask*(1+slip) if s==1 else bid*(1-slip)
            if self.tr_scalping:
                r=q['stop_distance']; stop,target=tr_levels(fill,s,r)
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
            if self.tr_hybrid: self.position.update(signal_atr5=q.get('signal_atr5'),stop_basis='max_tr_atr5')
            self.init_excursion(now)
            self.observe_excursion(bid,ask,now)
            return {'event':'entry'}
        p=self.position
        if p is None: self.pending=None; return None
        s=p['side']; size=p['qty']
        if size>(bid_size if s==1 else ask_size): return None
        fill=bid*(1-slip) if s==1 else ask*(1+slip); f=fill*size*fee
        pnl=s*size*(fill-p['entry'])-f-p['entry_fee']; self.balance+=pnl+p['entry_fee']; self.trades+=1
        if pnl>0: self.wins+=1; self.gp+=pnl
        else: self.gl-=pnl
        self.observe_pnl(pnl,now)
        record=dict(p,giveback_usdc=p['mfe_usdc']-pnl,exit=fill,exit_ms=now,exit_signal=q['signal_price'],exit_delay_ms=now-q['signal_ms'],reason=q['reason'],pnl=pnl,exit_fee=f,balance=self.balance,mode=self.mode)
        self.position=None; self.pending=None; self.mark(bid,ask,now)
        return {'event':'exit','trade':record}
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
        if now is not None: self.observe_excursion(bid,ask,now)
    def equity(self,bid=None,ask=None):
        p=self.position
        if not p: return self.balance
        price=(bid if p['side']==1 else ask) or self.last or p['entry']; price*=1-p['side']*self.cfg.extra_slip_pct/100
        return self.balance+p['side']*p['qty']*(price-p['entry'])-p['qty']*price*self.cfg.fee_pct/100
    def state(self,bid=None,ask=None):
        return {'mode':self.mode,'enabled':self.enabled,'balance':self.balance,'equity':self.equity(bid,ask),'drawdown_pct':100*self.dd,'peak':self.peak,'trades':self.trades,'wins':self.wins,'gp':self.gp,'gl':self.gl,'profit_factor':self.gp/self.gl if self.gl else None,'position':self.position,'pending':self.pending,'watch':self.watch,'rejected':self.rejected,'warmup_bars':len(self.bars)}
