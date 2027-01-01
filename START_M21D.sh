#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
conf=/etc/systemd/system/lighterbot.service.d/96-paper335m21d.conf
[[ $EUID -eq 0 && -f "$conf" ]] || { echo '21D not installed';exit 1; }
cmp -s "$conf" paper335m21d.conf || { echo 'Unexpected 21D settings';exit 1; }
systemctl start lighterbot.service
python3 - <<'PY'
import time,json,urllib.request,urllib.error
url='http://127.0.0.1:8001/'
ids={'v321_r35_m21d'}
def call(path,post=False):
 with urllib.request.urlopen(urllib.request.Request(url+path,method='POST' if post else 'GET'),timeout=20) as r:return json.load(r)
for i in range(120):
 try:
  s=call('status')
  if s['version']!='1.3.35-study' or not s['paper_only'] or len(s['accounts'])!=76 or not ids<={x['mode'] for x in s['accounts']}:raise SystemExit('Wrong instance; no start')
  x=call('paper/group/study335m21d/start',True)
  if not set(x['changed'])<=ids:raise SystemExit('Unexpected account change')
  s=call('status');enabled={a['mode'] for a in s['accounts'] if a['enabled']}
  if not ids<=enabled:raise SystemExit('21D halted or disabled; no reset')
  print('21D paper accounts started,',len(enabled),'of 76 active; group action did not change original 75')
  break
 except urllib.error.HTTPError as ex:
  if ex.code!=409:raise
 except OSError:pass
 time.sleep(5)
else:raise SystemExit('Not ready; check status/warmup or journal; do not bypass')
PY
