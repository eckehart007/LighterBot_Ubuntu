#!/usr/bin/env bash
# Start only MAIN23–33 after feeds and indicator warmup. No reset.
# Optional argument rolling7 or weekly: set allocation policy while stopped.
set -euo pipefail
URL=http://127.0.0.1:8001
PLAN="${1:-rolling7}"
[[ "$PLAN" == rolling7 || "$PLAN" == weekly ]] || { echo 'Usage: start_new_v327.sh [rolling7|weekly]' >&2; exit 1; }
ids=(v321_main{23..26}_sma_v31_5m v321_main27_main16_atr_max2 v321_main28_main17_atr_max2 v321_main29_main18_atr_max2 v321_main30_main19_atr_max2 v321_main31_main20_atr_max2 v321_main32_main21_atr_max2 v321_main33_main22_atr_max2)
curl -fsS --max-time 15 "$URL/status" | python3 -c 'import json,sys;s=json.load(sys.stdin);assert s["version"]=="1.3.27-main33-sma-atr-cap" and s["paper_only"] is True;assert all(s[k]["connected"] and not s[k]["stale"] for k in ("market","depth_market")),"Feed not fresh";assert all(s["warmup"]["bars"].get(k,0)>=n for k,n in (("2m",35),("3m",35),("5m",206))),"Candle warmup not ready";assert s["hourly_regime"]["ready"],"Hourly regime not ready";a={x["mode"]:x for x in s["accounts"]};assert all(not a[m]["enabled"] and not a[m]["position"] and not a[m]["pending"] and not a[m]["risk_halt"] for m in sys.argv[1:]),"New accounts must be stopped, flat and not risk-halted"' "${ids[@]}"
rolling=false; [[ "$PLAN" != rolling7 ]] || rolling=true
for id in "${ids[@]}";do
 curl -fsS --max-time 15 -H 'Content-Type: application/json' -d "{\"rolling7\":$rolling}" "$URL/capital/compound/$id";echo
 done
for id in "${ids[@]}";do
 curl -fsS --max-time 15 -X POST "$URL/paper/$id/start" >/dev/null;echo "Started $id ($PLAN)"
 done
