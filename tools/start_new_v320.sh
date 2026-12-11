#!/usr/bin/env bash
set -euo pipefail
URL=http://127.0.0.1:8001
# Check that we are talking to the new PAPER ONLY backend with fresh feeds.
STATUS=$(mktemp);trap 'rm -f "$STATUS"' EXIT
curl -fsS --max-time 10 "$URL/status" > "$STATUS"
python3 - "$STATUS" <<'PY'
import json,sys
s=json.load(open(sys.argv[1]));assert s['version']=='1.3.20-profit-reserve' and s['paper_only'] is True
assert all(s[k]['connected'] and not s[k]['stale'] for k in ('market','depth_market')), 'Feed offline/stale; do not start.'
assert s['warmup']['bars']['3m']>=3, 'Wait for completed 3m candles.'
a=[x for x in s['accounts'] if x['mode'].startswith('v320_')];assert len(a)==7
assert not any(x['risk_halt'] for x in a), 'A new account is halted. Inspect before starting.'
print('New modes:',len(a),'feed OK')
PY
while IFS= read -r mode; do
  curl -fsS --max-time 20 -X POST "$URL/paper/$mode/start" >/dev/null
  echo "Started $mode"
done < <(python3 -c 'import json,sys; print("\n".join(x["mode"] for x in json.load(open(sys.argv[1]))["accounts"] if x["mode"].startswith("v320_")))' "$STATUS")
