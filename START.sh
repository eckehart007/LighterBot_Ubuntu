#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
conf=/etc/systemd/system/lighterbot.service.d/91-paper335.conf
unit=lighterbot.service
[[ $EUID -eq 0 && -f "$conf" ]] || { echo 'Need root and installed paper335.';exit 1; }
cmp -s "$conf" paper335.conf || { echo 'Different drop-in. No start.';exit 1; }
[[ $(systemctl show -p ExecStart --value "$unit") == *'/opt/LighterBot_Ubuntu/paper335/server/run335.py'* && $(systemctl show -p StateDirectory --value "$unit") == lighterbot335 ]] || { echo 'Wrong active systemd definition. No start.';exit 1; }
systemctl start "$unit"
python3 - <<'PY'
import urllib.request as web, urllib.error as err, time,json
from pathlib import Path
spec=json.loads(Path('server/study335.json').read_text())
expected=set(spec['controls'])|set(spec['tests'])
assert len(expected)==62
def call(path,post=False):
    req=web.Request('http://127.0.0.1:8001/'+path,method='POST' if post else 'GET')
    with web.urlopen(req,timeout=20) as r:return json.load(r)
for i in range(120):
    try:
        s=call('status')
        if s['version']!='1.3.35-study' or s['paper_only'] is not True:raise SystemExit('Wrong instance. No account start.')
        if {x['mode'] for x in s['accounts']}!=expected or not all(x['recommended'] for x in s['accounts']):raise SystemExit('Unexpected inventory. No account start.')
        r=call('paper/group/study335/start',True)
        d=call('status')
        n=sum(x['recommended'] and x['enabled'] for x in d['accounts'])
        print('PAPER 1.3.35 | enabled',n,'/ 62 | newly started',len(r['changed']),'| risk halted',len(r['risk_halted_skipped']))
        if n!=62:raise SystemExit('Inspect risk-halted or disabled accounts. No reset performed.')
        print('OK  http://127.0.0.1:8001/dashboard/study')
        break
    except err.HTTPError as ex:
        if ex.code!=409:raise
        if i%6==0:print('Waiting for current quotes, depth, candles and ATR...',flush=True)
    except (OSError,err.URLError) as ex:
        if i%6==0:print('Waiting for service',ex,flush=True)
    time.sleep(5)
else:raise SystemExit('Start unconfirmed. Inspect journalctl -u lighterbot.service -n 40; retry bash START.sh. No reset performed.')
PY
