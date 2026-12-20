#!/bin/bash
set -euo pipefail
python3 - <<'PY'
import urllib.request as web, urllib.error as err, time,json
def call(path,post=False):
    req=web.Request('http://127.0.0.1:8001/'+path,method='POST' if post else 'GET')
    with web.urlopen(req,timeout=20) as r:return json.load(r)
for i in range(90):
    try:
        s=call('status')
        if s['version']!='1.3.34-study' or s['paper_only'] is not True:raise SystemExit('Wrong instance. No start.')
        if len(s['accounts'])!=481 or sum(bool(x['recommended']) for x in s['accounts'])!=276:raise SystemExit('Unexpected inventory')
        r=call('paper/group/study334/start',True)
        d=call('status')
        n=sum(x['recommended'] and x['enabled'] for x in d['accounts'])
        print('PAPER 1.3.34 | enabled',n,'/ 276 | newly started',len(r['changed']),'| risk halted',len(r['risk_halted_skipped']))
        if not d['study_ready']['adaptive']:print('20-day median pending. Adaptive entries blocked until data arrives.')
        if n!=276:raise SystemExit('Inspect halted or disabled accounts. No reset performed.')
        print('OK  http://127.0.0.1:8001/dashboard/study')
        break
    except err.HTTPError as ex:
        if ex.code!=409:raise
        if i%6==0:print('Waiting for live quotes, depth, candles and ATR',s['warmup'],s['study_ready'],flush=True)
    except (OSError,err.URLError) as ex:
        if i%6==0:print('Waiting for service',ex,flush=True)
    time.sleep(5)
else:raise SystemExit('Start unconfirmed. Inspect journalctl -u lighterbot.service -n 40. Retry bash START.sh')
PY
