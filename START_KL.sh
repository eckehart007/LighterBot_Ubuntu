#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
conf=/etc/systemd/system/lighterbot.service.d/92-paper335kl.conf
[[ $EUID -eq 0 && -f "$conf" ]] || { echo 'KL not installed';exit 1; }
cmp -s "$conf" paper335kl.conf || { echo 'Unexpected KL settings; no start';exit 1; }
systemctl start lighterbot.service
python3 - <<'PY'
import time,json,urllib.request,urllib.error
url='http://127.0.0.1:8001/'
ids={'v321_r35_m38k','v321_r35_m38l','v321_r35_m38i4','v321_r35_m38j3','v321_r35_m38j4','v321_r35_m38j5','v321_r35_m38j6'}
def call(path,post=False):
 with urllib.request.urlopen(urllib.request.Request(url+path,method='POST' if post else 'GET'),timeout=20) as r:return json.load(r)
for i in range(120):
 try:
  s=call('status')
  if s['version']!='1.3.35-study' or not s['paper_only'] or len(s['accounts'])!=69 or not ids<={x['mode'] for x in s['accounts']}:raise SystemExit('Wrong instance; no start')
  r=call('study335/adaptive')
  if r['fault']:raise SystemExit('Adaptive shadow fault: '+r['fault'])
  x=call('paper/group/study335kl/start',True)
  s=call('status');enabled={a['mode'] for a in s['accounts'] if a['enabled']}
  if not ids<=enabled:raise SystemExit('KL halted or disabled; no reset')
  print('Seven new paper accounts started, original 62 not changed by this group action')
  break
 except urllib.error.HTTPError as ex:
  if ex.code!=409:raise
 except OSError:pass
 time.sleep(5)
else:raise SystemExit('Not ready; check status/warmup or journal; do not bypass')
PY
