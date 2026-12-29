#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
conf=/etc/systemd/system/lighterbot.service.d/93-paper335best8.conf
[[ $EUID -eq 0 && -f "$conf" ]] || { echo 'BEST8 not installed';exit 1; }
cmp -s "$conf" paper335best8.conf || { echo 'Unexpected BEST8 settings';exit 1; }
systemctl start lighterbot.service
python3 - <<'PY'
import time,json,urllib.request,urllib.error
url='http://127.0.0.1:8001/'
mode='v321_r35_m38best8'
def call(path,post=False):
 with urllib.request.urlopen(urllib.request.Request(url+path,method='POST' if post else 'GET'),timeout=20) as r:return json.load(r)
for i in range(120):
 try:
  s=call('status')
  if s['version']!='1.3.35-study' or not s['paper_only'] or len(s['accounts'])!=70 or mode not in {x['mode'] for x in s['accounts']}:raise SystemExit('Wrong instance; no start')
  x=call('paper/group/study335best8/start',True)
  if not set(x['changed'])<={mode}:raise SystemExit('Unexpected account change')
  s=call('status');enabled={a['mode'] for a in s['accounts'] if a['enabled']}
  if mode not in enabled:raise SystemExit('BEST8 halted or disabled; no reset')
  print('BEST8 paper account started,',len(enabled),'of 70 active; group action did not change original 69')
  break
 except urllib.error.HTTPError as ex:
  if ex.code!=409:raise
 except OSError:pass
 time.sleep(5)
else:raise SystemExit('Not ready; check status/warmup or journal; do not bypass')
PY
