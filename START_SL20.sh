#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
conf=/etc/systemd/system/lighterbot.service.d/94-paper335sl20.conf
[[ $EUID -eq 0 && -f "$conf" ]] || { echo 'SL20 not installed';exit 1; }
cmp -s "$conf" paper335sl20.conf || { echo 'Unexpected SL20 settings';exit 1; }
systemctl start lighterbot.service
python3 - <<'PY'
import time,json,urllib.request,urllib.error
url='http://127.0.0.1:8001/'
ids={'v321_r35_m38fixed20','v321_r35_m38trail20','v321_r35_m38fixedtrailtp','v321_r35_m38bothtrail'}
def call(path,post=False):
 with urllib.request.urlopen(urllib.request.Request(url+path,method='POST' if post else 'GET'),timeout=20) as r:return json.load(r)
for i in range(120):
 try:
  s=call('status')
  if s['version']!='1.3.35-study' or not s['paper_only'] or len(s['accounts'])!=74 or not ids<={x['mode'] for x in s['accounts']}:raise SystemExit('Wrong instance; no start')
  x=call('paper/group/study335sl20/start',True)
  if not set(x['changed'])<=ids:raise SystemExit('Unexpected account change')
  s=call('status');enabled={a['mode'] for a in s['accounts'] if a['enabled']}
  if not ids<=enabled:raise SystemExit('SL20 halted or disabled; no reset')
  print('SL20 paper accounts started,',len(enabled),'of 74 active; group action did not change original 70')
  break
 except urllib.error.HTTPError as ex:
  if ex.code!=409:raise
 except OSError:pass
 time.sleep(5)
else:raise SystemExit('Not ready; check status/warmup or journal; do not bypass')
PY
