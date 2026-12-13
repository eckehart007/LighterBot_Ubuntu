#!/usr/bin/env bash
# Paper-only upgrade after git pull in the LIVE checkout. Do not copy DB to /tmp.
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LIVE="${LIGHTERBOT_SERVER_DIR:-/opt/LighterBot_Ubuntu/server}"
DATA="${LIGHTERBOT_DATA_DIR:-/var/lib/private/lighterbot}"
DB="$DATA/lighterbot.sqlite3"; MANIFEST="$DATA/active_strategies.json"
SERVICE=lighterbot.service; URL=http://127.0.0.1:8001
[[ $(id -u) == 0 ]] || { echo 'Run as root.' >&2; exit 1; }
[[ "$(realpath "$REPO/server")" == "$(realpath "$LIVE")" ]] || { echo 'V326 installer is for the live Git checkout; copy/commit the release and git pull first.' >&2; exit 1; }
[[ -f "$LIVE/storage.py" && -f "$DB" && -f "$MANIFEST" && -x "$REPO/.venv/bin/python" ]] || { echo 'Missing existing service files, virtualenv, database or manifest; refusing.' >&2; exit 1; }
grep -q "1.3.26-trading-costs" "$LIVE/app.py" || { echo 'Git pull V326 first.' >&2; exit 1; }
# Always take the backup on the root filesystem. A full RAM tmpfs previously caused OOM.
systemctl stop "$SERVICE"
if systemctl is-active --quiet "$SERVICE";then echo 'Service did not stop';exit 1;fi
BACKUP="$(mktemp -d /root/lighterbot-v326-backup-XXXXXXXX)"
python3 - "$DB" "$MANIFEST" "$BACKUP" <<'PY'
import sys,pathlib,sqlite3,json,shutil
p=pathlib.Path(sys.argv[1]);m=pathlib.Path(sys.argv[2]);b=pathlib.Path(sys.argv[3]);a=json.loads(m.read_text());modes=a['active_modes']
assert a['schema']==1 and modes and len(set(modes))==len(modes),'Invalid manifest'
assert all(any(x.startswith(f'v321_main{i:02d}_') for x in modes) for i in range(1,17)), 'Expected existing V322 or V323 MAIN manifest'
wal=pathlib.Path(str(p)+'-wal');need=p.stat().st_size+(wal.stat().st_size if wal.exists() else 0)
assert shutil.disk_usage(b).free>need*1.3,'Not enough backup disk space in /root'
with sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True) as src:
    with sqlite3.connect(b/'lighterbot.sqlite3') as dst:
        src.backup(dst)
        assert dst.execute('pragma quick_check').fetchone()[0]=='ok','Backup failed quick_check'
shutil.copy2(m,b/'active_strategies.json')
print('Backup verified:',b,flush=True)
PY
git -C "$REPO" rev-parse HEAD > "$BACKUP/new-git-commit.txt"
if [[ -f /root/lighterbot_before_v326_commit.txt ]];then cp -p /root/lighterbot_before_v326_commit.txt "$BACKUP/previous-git-commit.txt";fi
# Compile changed sources without touching the application database.
"$REPO/.venv/bin/python" -m py_compile "$LIVE/app.py" "$LIVE/v321.py" "$LIVE/hourly_regime.py" "$LIVE/capital_plan.py" "$LIVE/ui_metrics.py" "$LIVE/trading_costs.py"
# Startup appends missing IDs to the manifest. Existing accounts and states are retained.
systemctl start "$SERVICE"
verified=0
for i in {1..30}; do
 if curl -fsS --max-time 10 "$URL/status" > "$BACKUP/status-after.json";then
  if python3 - "$BACKUP" "$MANIFEST" <<'PY'
import json,sys,pathlib
b=pathlib.Path(sys.argv[1]);s=json.load(open(b/'status-after.json'));old=set(json.load(open(b/'active_strategies.json'))['active_modes']);new=set(json.load(open(sys.argv[2]))['active_modes']);a=s['accounts'];by={x['mode']:x for x in a};main=sorted((x for x in a if x.get('main_candidate')),key=lambda x:x['main_rank'])
expected={'v321_main17_main16_usa_3m','v321_main18_main16_usa_3m','v321_main19_main17_low_vol_2m','v321_main20_main17_low_vol_2m','v321_main21_main18_low_vol_2m','v321_main22_main18_low_vol_2m'}
assert s['version']=='1.3.26-trading-costs' and s['paper_only'] is True
assert old<=new and new==set(by) and new-old==expected-old,'Unexpected inventory changes'
assert [x['main_rank'] for x in main]==list(range(1,23))
for mode in expected:
 x=by[mode];assert x['capital_plan'] and x['usa_filters'] and x['leg_specs'][2]['rr']==(.5 if x['main_rank'] in (17,19,20) else .25)
 if x['main_rank']>=19:assert x['low_vol_filters']['rr']==(.5 if x['main_rank'] in (19,21) else .25) and 2 in x['component_timeframes']
 if mode not in old:assert not x['enabled'] and not x['position'] and not x['pending'] and abs(x['trading_capital']*1.1-x['balance'])<1e-6
assert all('avg_daily_return_pct' in x and 'total_return_pct' in x for x in main)
assert all('trading_costs' in x and x['trading_costs']['funding_pnl_usdc'] is None for x in a)
print('Verified',len(a),'accounts, MAIN 1–22, UI metrics; existing inventory retained.')
PY
  then verified=1;break;fi
 fi
 sleep 2
done
if [[ "$verified" != 1 ]];then systemctl stop "$SERVICE";echo "Startup verification failed; service stopped. Backup: $BACKUP. Inspect journal. Do not restore DB blindly." >&2;exit 1;fi
echo "V326 running. Backup: $BACKUP"
echo 'Existing enabled flags and account history preserved. No reset.'
