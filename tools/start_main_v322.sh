#!/usr/bin/env bash
set -euo pipefail
URL=http://127.0.0.1:8001
curl -fsS --max-time 15 "$URL/status" | python3 -c 'import json,sys;s=json.load(sys.stdin);assert s["version"]=="1.3.22-main-regime-compound" and s["paper_only"] is True;assert all(s[k]["connected"] and not s[k]["stale"] for k in ("market","depth_market")),"Feed not fresh";assert all(s["warmup"]["bars"].get(k,0)>=35 for k in ("3m","5m")),"MACD warmup not ready";assert s["hourly_regime"]["ready"],"Hourly regime not ready";assert sum(bool(a.get("main_candidate")) for a in s["accounts"])==16'
curl -fsS --max-time 30 -X POST "$URL/paper/group/main/start"
echo
