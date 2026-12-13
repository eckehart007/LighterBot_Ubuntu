#!/usr/bin/env bash
# Starts all 22 MAIN accounts, not the research accounts. Existing state retained.
set -euo pipefail
URL=http://127.0.0.1:8001
curl -fsS --max-time 15 "$URL/status" | python3 -c 'import json,sys;s=json.load(sys.stdin);assert s["version"]=="1.3.25-main22-multi-regime" and s["paper_only"] is True;assert all(s[k]["connected"] and not s[k]["stale"] for k in ("market","depth_market")),"Feed not fresh";assert all(s["warmup"]["bars"].get(k,0)>=n for k,n in (("2m",35),("3m",35),("5m",21))),"MACD/EMA/Bollinger warmup not ready";assert s["hourly_regime"]["ready"],"Hourly regime not ready";assert sorted(a["main_rank"] for a in s["accounts"] if a.get("main_candidate"))==list(range(1,23))'
curl -fsS --max-time 30 -X POST "$URL/paper/group/main/start"
echo
