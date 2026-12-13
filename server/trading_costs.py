"""Paper execution attribution, observational only. All amounts in USDC.

For each fill: signed signal-to-fill difference = signal-to-mid drift +
mid-to-touch spread + touch-to-book depth + book-to-fill extra slip.
Fees are separate. Drift is a proxy, not isolated network latency.
Only fully observed, closed round trips enter the closed-trade totals.
"""
from copy import deepcopy
from math import isfinite, isclose

KEYS=('spread_usdc','depth_usdc','extra_slippage_usdc','signal_drift_usdc','fees_usdc','turnover_usdc')

def zero():return dict.fromkeys(KEYS,0.)

def total(a):return sum(a[k] for k in ('spread_usdc','depth_usdc','extra_slippage_usdc','fees_usdc'))

def add(a,b):
    for k in KEYS:a[k]+=b[k]

def new_ledger(now):
    return dict(schema=1,since_ms=now,closed_trades=0,net_pnl_usdc=0.,closed=zero(),active=None,invalid_fills=0)

def fill_cost(action,bid,ask,qty,price,signal,fee,fills=None):
    if action not in ('buy','sell'):raise ValueError('action')
    if not all(isfinite(x) for x in (bid,ask,qty,price,signal,fee)) or not (0<bid<=ask and qty>0 and price>0 and signal>0 and fee>=0):raise ValueError('fill inputs')
    s=1 if action=='buy' else -1;mid=(bid+ask)/2;best=ask if s==1 else bid
    if fills:
        if not all(isfinite(f[k]) and f[k]>0 for f in fills for k in ('qty_btc','price','book_price')):raise ValueError('depth fill')
        if not isclose(sum(f['qty_btc'] for f in fills),qty,rel_tol=1e-8,abs_tol=1e-12):raise ValueError('fill qty mismatch')
        if not isclose(sum(f['price']*f['qty_btc'] for f in fills),price*qty,rel_tol=1e-8,abs_tol=1e-9):raise ValueError('fill value mismatch')
        raw=sum(f['book_price']*f['qty_btc'] for f in fills)
    else:raw=best*qty
    return dict(spread_usdc=s*(best-mid)*qty,depth_usdc=s*(raw-best*qty),extra_slippage_usdc=s*(price*qty-raw),signal_drift_usdc=s*(mid-signal)*qty,fees_usdc=fee,turnover_usdc=price*qty)

def observe(ledger,kind,position,trade,execution,bid,ask,pending,fee_pct):
    """Called exactly once per real paper fill event, before durable state write."""
    if kind not in ('entry','exit','partial_exit','ladder_exit'):return
    try:
        qty=float(execution['filled_qty_btc']);price=float(execution['fill_price'] if execution.get('fill_price') is not None else position['entry'])
        fee=float(position['entry_fee']) if kind=='entry' else qty*price*fee_pct/100
        c=fill_cost(execution['action'],bid,ask,qty,price,float(pending['signal_price']),fee,execution.get('fills'))
        execution['trading_costs']=dict(c,execution_cost_usdc=total(c))
        entry_ms=position['entry_ms']
        if kind=='entry':ledger['active']=dict(entry_ms=entry_ms,qty=qty,exited_qty=0.,cost=zero())
        a=ledger['active']
        if a is None or a['entry_ms']!=entry_ms:
            if kind=='exit':ledger['active']=None
            return # upgrade during an existing trade: do not claim a complete round trip
        add(a['cost'],c)
        if kind!='entry':a['exited_qty']+=qty
        if kind=='exit':
            ledger['active']=None
            if not isclose(a['qty'],a['exited_qty'],rel_tol=1e-8,abs_tol=1e-12):raise ValueError('round trip qty mismatch')
            net=float(trade['pnl']);fees=float(trade['entry_fee'])+float(trade['exit_fee'])
            if not isfinite(net) or not isclose(fees,a['cost']['fees_usdc'],rel_tol=1e-8,abs_tol=1e-8):raise ValueError('round trip fee mismatch')
            add(ledger['closed'],a['cost']);ledger['closed_trades']+=1;ledger['net_pnl_usdc']+=net
            trade['trading_costs']=dict(a['cost'],execution_cost_usdc=total(a['cost']),gross_mid_pnl_usdc=net+total(a['cost']),gross_signal_pnl_usdc=net+total(a['cost'])+a['cost']['signal_drift_usdc'],net_pnl_usdc=net)
    except (KeyError,TypeError,ValueError,ArithmeticError):
        # Missing diagnostics must never prevent the paper trade from being persisted.
        ledger['invalid_fills']+=1;ledger['active']=None

def summary(ledger,trade_count,has_position):
    n=ledger['closed_trades'];c=ledger['closed'];net=ledger['net_pnl_usdc'];cost=total(c);a=ledger['active']
    return dict(since_ms=ledger['since_ms'],closed_trades=n,untracked_closed_trades=max(0,trade_count-n),invalid_fills=ledger['invalid_fills'],**{k:v if n else None for k,v in c.items()},execution_cost_usdc=cost if n else None,avg_roundtrip_cost_usdc=cost/n if n else None,avg_roundtrip_cost_pct=100*cost/(c['turnover_usdc']/2) if n and c['turnover_usdc'] else None,gross_mid_pnl_usdc=net+cost if n else None,gross_signal_pnl_usdc=net+cost+c['signal_drift_usdc'] if n else None,net_pnl_usdc=net if n else None,funding_pnl_usdc=None,open_execution_cost_usdc=total(a['cost']) if has_position and a else None,open_untracked=bool(has_position and not a))
