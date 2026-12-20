"""Read-only Lighter L2 book and independent paper market fills."""
import math
from paper import Paper
from analytics import exit_attempt
from strategy import tr_levels, tr_entry_allowed, LADDER_TARGETS, LADDER_STOPS

ENTRY_SLIP_PCT = 0.005  # worst individual level vs best quote, excluding configured extra slip
MIN_FILL = 0.50
EPS = 1e-12


class OrderBook:
    def __init__(self):
        self.bids = {}
        self.asks = {}
        self.nonce = None
        self.ts = 0

    def apply(self, msg):
        kind = msg['type']
        b = msg['order_book']
        n = int(b['nonce'])
        ts = int(msg['timestamp'])
        if b.get('code', 0) != 0:
            raise ValueError('Order book returned an error')
        if kind == 'subscribed/order_book':
            self.bids.clear(); self.asks.clear()
        elif kind == 'update/order_book':
            if self.nonce is None or int(b['begin_nonce']) != self.nonce or n < self.nonce or ts < self.ts:
                raise ValueError('Order book continuity lost; fresh snapshot required')
        else:
            raise ValueError('Unexpected order book message')
        for name in ('bids', 'asks'):
            levels = getattr(self, name)
            for level in b[name]:
                price, size = float(level['price']), float(level['size'])
                if not (math.isfinite(price) and math.isfinite(size) and price > 0 and size >= 0):
                    raise ValueError('Invalid order book level')
                if size == 0: levels.pop(price, None)
                else: levels[price] = size
        if len(self.bids)+len(self.asks)>100000: raise ValueError("Order book size safety limit exceeded")
        self.nonce, self.ts = n, ts

    def levels(self):
        return sorted(self.bids.items(), reverse=True), sorted(self.asks.items())


def entry_sweep(levels, side, balance, stop, cfg, stop_distance=None, signal_price=None, entry_limit=None,risk_scale=1.):
    """Quantity at best quote is the original target. Deeper fills must also obey both budgets."""
    if entry_limit is None: entry_limit=stop_distance
    best = levels[0][0]
    slip = cfg.extra_slip_pct / 100
    fee = cfg.fee_pct / 100
    first = best * (1 + side*slip)
    risk = side*(first-stop)*risk_scale if stop_distance is None else stop_distance
    cap = balance/(1+fee)
    risk_cap = balance*cfg.risk_pct/100
    wanted = min(cap/first, risk_cap/risk) if risk > 0 and balance > 0 else 0.
    qty = value = risk_used = available = 0.
    fills = []
    for raw, size in levels:
        if side*(raw-best)/best*100 > ENTRY_SLIP_PCT + EPS: break
        px = raw*(1+side*slip)
        if signal_price is not None and not tr_entry_allowed(px,side,signal_price,entry_limit): break
        available += size
        r = side*(px-stop)*risk_scale if stop_distance is None else stop_distance
        if r <= 0 or wanted-qty <= EPS: continue
        take = max(0., min(size, wanted-qty, (cap-value)/px, (risk_cap-risk_used)/r))
        if take <= EPS: continue
        qty += take; value += px*take; risk_used += r*take
        fills.append({'price':px,'qty_btc':take,'book_price':raw})
    return wanted, qty, value, available, fills


class DepthPaper(Paper):
    """Same signals and trailing as baseline, with depth-limited entry and partial market exit."""
    def quote_depth(self, now, bids, asks, quote_ms, nonce):
        self.clear_outside_session(now)
        if not bids or not asks: return None
        bid, bs = bids[0]; ask, az = asks[0]
        if not (0 < bid <= ask and 0 <= now-quote_ms <= self.cfg.max_quote_age_ms): return None
        self.mark(bid, ask,now)
        q = self.pending
        if not q or now < q['due'] or quote_ms < q['due']: return None
        cfg = self.cfg
        fee = cfg.fee_pct/100
        slip = cfg.extra_slip_pct/100
        if q['kind'] == 'entry':
            s = q['side']
            if not self.allows_side(s) or not self.permits_entry(s,q.get('pattern_code')) or not self.session_allows(quote_ms):
                self.pending=None;self.rejected+=1
                return {'event':'entry_skipped','rejection':dict(mode=self.mode,reason='entry_filter_changed',reasons=['entry_filter_changed'],rejected_ms=now,signal_ms=q.get('signal_ms'),pattern=q.get('pattern'),signal_id=q.get('signal_id'),side='long' if s==1 else 'short')}
            levels = asks if s == 1 else bids; best = levels[0][0]
            entry_limit=q.get('max_entry_adverse_price',q.get('stop_distance')) if self.tr_scalping else None
            wanted, qty, value, available, fills = entry_sweep(levels,s,self.entry_capital(),q['stop'],cfg,q.get('stop_distance') if self.tr_scalping or self.experiment['atr14_mult'] is not None or getattr(self,'fixed_entry_distance',False) else None,q['signal_price'] if self.tr_scalping else None,entry_limit,getattr(self,'stop_scale',1.))
            self.pending = None
            reason = None
            if not self.enabled: reason = 'strategy_disabled'
            elif self.balance <= 0: reason = 'no_capital'
            elif self.tr_scalping and not tr_entry_allowed(best*(1+s*slip),s,q['signal_price'],entry_limit): reason = 'entry_slippage_limit'
            elif wanted <= EPS: reason = 'stop_crossed_or_invalid_size'
            elif qty <= EPS or qty/wanted + EPS < MIN_FILL: reason = 'insufficient_depth_within_slippage'
            fill = value/qty if qty > EPS else best*(1+s*slip)
            stop,target=self.levels(fill,q);q=dict(q,stop=stop)
            if stop<=0 or target<=0:reason='invalid_levels'
            elif not reason and getattr(self,'cost_multiple',0) and s*(target-fill)<fill*self.cost_multiple*.0064/100:reason='min_tp_cost'
            diagnostic = dict(mode=self.mode,side='long' if s==1 else 'short',pattern=q['pattern'],signal_ms=q['signal_ms'],due_ms=q['due'],quote_ms=quote_ms,delay_ms=now-q['signal_ms'],configured_latency_ms=cfg.latency_ms,quote_age_ms=now-quote_ms,signal_price=q['signal_price'],breakout_level=q.get('level'),stop=q['stop'],candidate_fill=fill,requested_qty_btc=wanted,available_qty_btc=available,fillable_qty_btc=qty,bid=bid,ask=ask,bid_size_btc=bs,ask_size_btc=az,spread_pct=100*(ask-bid)/((ask+bid)/2),balance_usdc=self.balance,depth_nonce=nonce,max_entry_slippage_pct=ENTRY_SLIP_PCT,minimum_fill_fraction=MIN_FILL)
            if self.tr_scalping:
                diagnostic.update(signal_tr=q['signal_tr'],entry_adverse_price=s*(fill-q['signal_price']),max_entry_adverse_price=entry_limit)
                if reason=='insufficient_depth_within_slippage':
                    # Report a signal-price-limited depth skip separately if the cap
                    # actually excludes book liquidity within the legacy depth bound.
                    if any(s*(raw-best)/best*100 <= ENTRY_SLIP_PCT+EPS and not tr_entry_allowed(raw*(1+s*slip),s,q['signal_price'],entry_limit) for raw,_ in levels):
                        reason='insufficient_depth_within_entry_limit'
            if self.uses_atr5: diagnostic.update(signal_atr5=q.get('signal_atr5'),stop_basis=self.stop_basis)
            if reason:
                self.rejected += 1
                return {'event':'entry_skipped','rejection':dict(diagnostic,reason=reason,reasons=[reason],rejected_ms=now,rejected_count=self.rejected)}
            f=value*fee; self.balance-=f
            self.position=dict(side=s,entry=fill,qty=qty,stop=q['stop'],target=target,entry_fee=f,entry_ms=now,pattern=q['pattern'],entry_signal=q['signal_price'],entry_delay_ms=now-q['signal_ms'],entry_fills=fills,requested_qty_btc=wanted,fill_fraction=qty/wanted,entry_depth_slippage_pct=100*s*(fill/(1+s*slip)-best)/best,initial_qty=qty,closed_qty=0.,exit_value=0.,exit_fees=0.,exit_gross=0.)
            if self.tr_scalping: self.position.update(signal_tr=q['signal_tr'],stop_distance=q['stop_distance'],initial_stop=q['stop'],entry_adverse_price=diagnostic['entry_adverse_price'],max_entry_adverse_price=diagnostic['max_entry_adverse_price'])
            if self.uses_atr5: self.position.update(signal_atr5=q.get('signal_atr5'),stop_basis=self.stop_basis)
            if self.adaptive_micro:
                self.position.update(sl_multiplier=q.get('sl_multiplier',self.micro_sl_mult),
                    sl_cost_mean_pct=q.get('sl_cost_mean_pct'),sl_cost_samples=q.get('sl_cost_samples',0),
                    entry_mid_cost_usdc=s*(value-qty*(bid+ask)/2),
                    exit_mid_cost_usdc=0.)
            if self.ladder_profile:
                stage=self.first_ladder_stage
                self.position.update(ladder_stage=stage,ladder_peak=0.,ladder_profile=self.ladder_profile,target=fill*(1+s*LADDER_TARGETS[stage]))
            self.position.update(entry_style=q.get('entry_style'),timeframe=self.timeframe,run_started_ms=self.run_started_ms,experiment=dict(self.experiment),signal_atr14=q.get('signal_atr14'),signal_id=q.get('signal_id'))
            if self.experiment['atr14_mult'] is not None:self.position.update(stop_basis='atr'+str(self.experiment.get('atr_period',14)),stop_distance=q['stop_distance'],initial_stop=q['stop'])
            self.init_excursion(now)
            self.mark(bid,ask,now)
            return {'event':'entry','execution':dict(diagnostic,filled_qty_btc=qty,fill_fraction=qty/wanted,fills=fills)}
        p=self.position
        if not p: self.pending=None; return None
        s=p['side']; levels=bids if s==1 else asks
        # Do not consume unchanged displayed quantity again during a partial exit.
        # JSON string price keys survive restarts. An observed size change starts a new allowance.
        used=q.setdefault('depth_used',{})
        current={str(px):size for px,size in levels}
        for key in list(used):
            if key not in current or current[key]!=used[key][0]: used.pop(key)
        remaining=p['qty']; requested=min(remaining,q.get('ladder_remaining',remaining)); value=qty=0.; fills=[]
        for raw, size in levels:
            key=str(raw); old=used.get(key,[size,0.])[1]
            take=min(max(0.,size-old),requested-qty)
            if take<=EPS: continue
            px=raw*(1-s*slip); qty+=take; value+=take*px
            used[key]=[size,old+take]; fills.append({'price':px,'qty_btc':take,'book_price':raw})
            if requested-qty<=EPS: break
        available=sum(max(0.,size-used.get(str(raw),[size,0.])[1]) for raw,size in levels)+qty
        if qty<=EPS:
            exit_attempt(p,q,now,bid,ask,quote_ms,requested,available,0,reason='no_unconsumed_depth')
            return None
        diagnostic=exit_attempt(p,q,now,bid,ask,quote_ms,requested,available,qty,value/qty)
        f=value*fee; gross=s*(value-qty*p['entry'])
        self.balance+=gross-f
        p['closed_qty']+=qty; p['exit_value']+=value; p['exit_fees']+=f; p['exit_gross']+=gross
        if self.adaptive_micro and 'exit_mid_cost_usdc' in p:
            p['exit_mid_cost_usdc']+=s*(qty*(bid+ask)/2-value)
        p['qty']=max(0.,remaining-qty)
        execution=dict(diagnostic,fills=fills,remaining_qty_btc=p['qty'],depth_nonce=nonce)
        if 'ladder_stage' in q:
            q['ladder_remaining']=max(0.,q['ladder_remaining']-qty)
            if q['ladder_remaining']<=EPS and p['qty']>EPS:
                stage=q['ladder_stage']; p['ladder_stage']=stage+1
                self.ladder_stop(p,self.ladder_stage_stop(stage)); p['ladder_peak']=LADDER_TARGETS[stage]
                p['target']=p['entry']*(1+s*LADDER_TARGETS[stage+1]) if stage<4 else None
                self.pending=None
                self.mark(bid,ask,now)
                return {'event':'ladder_exit','execution':execution}
        if p['qty']>EPS:
            q['due']=now+cfg.latency_ms
            self.mark(bid,ask,now)
            return {'event':'partial_exit','execution':execution}
        pnl=p['exit_gross']-p['exit_fees']-p['entry_fee']
        self.trades+=1
        if pnl>0: self.wins+=1; self.gp+=pnl
        else: self.gl-=pnl
        self.observe_pnl(pnl,now)
        record=dict(p,giveback_usdc=p['mfe_usdc']-pnl,qty=p['closed_qty'],exit=p['exit_value']/p['closed_qty'],exit_ms=now,exit_signal=q['signal_price'],exit_delay_ms=now-q['signal_ms'],reason=q['reason'],pnl=pnl,exit_fee=p['exit_fees'],balance=self.balance,mode=self.mode)
        if self.adaptive_micro and 'entry_mid_cost_usdc' in p and 'exit_mid_cost_usdc' in p:
            cost_pct=100*(p['entry_mid_cost_usdc']+p['exit_mid_cost_usdc']+p['entry_fee']+p['exit_fees'])/(p['entry']*p['closed_qty'])
            record['roundtrip_cost_pct']=cost_pct
            self.record_micro_cost(cost_pct)
        self.position=None; self.pending=None; self.mark(bid,ask,now)
        return {'event':'exit','trade':record,'execution':execution}
