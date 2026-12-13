"""Read-only presentation metrics for the current paper test."""
import math
DAY_MS = 86400000

def number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)

def main_metrics(account, asof_ms):
    equity, base, start = (account.get(k) for k in ('equity', 'initial_equity', 'run_started_ms'))
    pnl = equity - base if number(equity) and number(base) and base > 0 else None
    total = 100 * pnl / base if pnl is not None else None
    days = max(0, (asof_ms - start) / DAY_MS) if number(start) and start > 0 and number(asof_ms) else None
    return dict(total_pnl=pnl, total_return_pct=total, test_duration_days=days,
                avg_daily_return_pct=total / days if total is not None and days is not None and days >= 1 else None)
