#!/usr/bin/env bash
# Start only MAIN19–22 after feeds and indicator warmup. No reset.
# Optional argument rolling7 or weekly: set allocation policy while stopped.
set -euo pipefail
URL=http://127.0.0.1:8001
PLAN="${1:-rolling7}"
[[ "$PLAN" == rolling7 || "$PLAN" == weekly ]] || { echo 'Usage: start_low_v325.sh [rolling7|weekly]' >&2; exit 1; }
ids=(v321_main19_main17_low_vol_2m v321_main20_main17_low_vol_2m v321_main21_main18_low_vol_2m v321_main22_main18_low_vol_2m)
curl -fsS --max-time 15 "$URL/status" | python3 -c 'import json,sys;s=json.load(sys.stdin);assert s["version"]=="1.3.25-main22-multi-regime" and s["paper_only"] is True;assert all(s[k]["connected"] and not s[k]["stale"] for k in ("market","depth_market")),"Feed not fresh";assert all(s["warmup"]["bars"].get(k,0)>=n for k,n in (("2m",35),("3m",35),("5m",21))),"Candle warmup not ready";assert s["hourly_regime"]["ready"],"Hourly regime not ready";a={x["mode"]:x for x in s["accounts"]};assert all(not a[m]["enabled"] and not a[m]["position"] and not a[m]["pending"] and not a[m]["risk_halt"] for m in sys.argv[1:]),"New accounts must be stopped, flat and not risk-halted"' "${ids[@]}"
rolling=false; [[ "$PLAN" != rolling7 ]] || rolling=true
for id in "${ids[@]}";do
 curl -fsS --max-time 15 -H 'Content-Type: application/json' -d "{\"rolling7\":$rolling}" "$URL/capital/compound/$id";echo
 done
for id in "${ids[@]}";do
 curl -fsS --max-time 15 -X POST "$URL/paper/$id/start" >/dev/null;echo "Started $id ($PLAN)"
 done
