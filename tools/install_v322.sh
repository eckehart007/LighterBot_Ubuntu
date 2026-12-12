#!/usr/bin/env bash
# Upgrade installed V1.3.20 or V1.3.21 PAPER ONLY, preserving data and enabled flags.
set -euo pipefail
STAGE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVER="${LIGHTERBOT_SERVER_DIR:-/opt/LighterBot_Ubuntu/server}"
DATA="${LIGHTERBOT_DATA_DIR:-/var/lib/private/lighterbot}"
DB="$DATA/lighterbot.sqlite3"; SERVICE=lighterbot; URL=http://127.0.0.1:8001
BACKUP="/root/lighterbot-v322-backup-$(date +%Y%m%d-%H%M%S)"
FILES=(app.py active_registry.py session.py dashboard.html v321.py hourly_regime.py capital_plan.py)
[[ $(id -u) == 0 && -f "$DB" && -f "$SERVER/storage.py" && -f "$SERVER/app.py" && -f "$DATA/active_strategies.json" && -f "$SERVER/v320.py" ]] || { echo 'Missing installed V1.3.20/21 database, manifest, app or storage.py.' >&2; exit 1; }
[[ "$(realpath "$STAGE/server")" != "$(realpath "$SERVER")" ]] || { echo 'Stage outside the live server directory.' >&2; exit 1; }
for name in "${FILES[@]}"; do [[ -f "$STAGE/server/$name" ]] || { echo "Missing $name"; exit 1; };done
mkdir -p "$BACKUP/server"
if systemctl is-active --quiet "$SERVICE"; then curl -fsS --max-time 15 "$URL/status" > "$BACKUP/status-before.json";fi
python3 - "$SERVER" "$DATA/active_strategies.json" "$DB" "$BACKUP" <<'PY'
import json,sys,shutil,pathlib
server=pathlib.Path(sys.argv[1]);p=pathlib.Path(sys.argv[3]);b=pathlib.Path(sys.argv[4]);m=json.load(open(sys.argv[2]));a=m['active_modes'];src=(server/'app.py').read_text()
versions=('1.3.20-profit-reserve','1.3.21-main-candidates')
found=[v for v in versions if "'version':'"+v+"'" in src or '"version":"'+v+'"' in src]
assert len(found)==1,'Expected V1.3.20/21 source; refusing unknown or already upgraded version'
v=found[0];assert m['schema']==1 and len(a)==len(set(a)) and a,'Invalid manifest'
assert sum(x.startswith('v321_') for x in a)==(16 if v==versions[1] else 0),'Unexpected previous strategy inventory'
if (b/'status-before.json').exists():
 s=json.load(open(b/'status-before.json'));assert s['version']==v and s['paper_only'] is True and set(a)=={x['mode'] for x in s['accounts']},'Manifest/status mismatch'
wal=pathlib.Path(str(p)+'-wal');need=p.stat().st_size+(wal.stat().st_size if wal.exists() else 0)
assert shutil.disk_usage(b).free>need*1.3,'Not enough backup disk space'
(b/'previous-version.txt').write_text(v)
print('Verified previous',v,len(a),'accounts (existing enabled flags will be restored)')
PY
systemctl stop "$SERVICE"
if systemctl is-active --quiet "$SERVICE";then echo 'Service did not stop';exit 1;fi
python3 - "$DB" "$BACKUP" <<'PY'
import sys,pathlib,sqlite3
p=pathlib.Path(sys.argv[1]);b=pathlib.Path(sys.argv[2])
with sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True) as src:
 with sqlite3.connect(b/'lighterbot.sqlite3') as dst:
  src.backup(dst)
  if dst.execute('pragma quick_check').fetchone()[0]!='ok':raise SystemExit('Backup failed quick_check')
PY
cp -p "$DATA/active_strategies.json" "$BACKUP/"
for name in "${FILES[@]}"; do
 if [[ -f "$SERVER/$name" ]];then cp -p "$SERVER/$name" "$BACKUP/server/$name";fi
 install -m 0644 "$STAGE/server/$name" "$SERVER/$name"
done
systemctl start "$SERVICE"
verified=0
for i in {1..30}; do
 if curl -fsS --max-time 10 "$URL/status" > "$BACKUP/status-after.json"; then
  if python3 - "$BACKUP" "$DATA/active_strategies.json" <<'PY'
import json,sys,pathlib
b=pathlib.Path(sys.argv[1]);s=json.load(open(b/'status-after.json'));old=json.load(open(b/'active_strategies.json'));new=json.load(open(sys.argv[2]));a=s['accounts'];before=set(old['active_modes']);after={x['mode'] for x in a};added=[x for x in a if x['mode'] not in before];previous=(b/'previous-version.txt').read_text()
assert s['version']=='1.3.22-main-regime-compound' and s['paper_only'] is True
assert before<=after and after==set(new['active_modes']) and len(added)==(7 if previous=='1.3.21-main-candidates' else 23)
assert all(x['mode'].startswith('v321_') and not x['enabled'] and not x['position'] and not x['pending'] for x in added)
main=sorted((x for x in a if x.get('main_candidate')),key=lambda x:x['main_rank']);assert [x['main_rank'] for x in main]==list(range(1,17))
for x in main[9:]:
 assert x['compound_mode']=='weekly' and x['hourly_filters'] and abs(x['trading_capital']*1.1-x['balance'])<1e-6 and abs(x['profit_reserve']-x['trading_capital']*.1)<1e-6
print('Verified',len(a),'accounts; 16 MAIN,',len(added),'new stopped accounts.')
PY
  then verified=1;break;fi
 fi
 sleep 2
done
if [[ $verified != 1 ]]; then systemctl stop "$SERVICE";echo "Startup verification failed; service stopped. Backup: $BACKUP. Inspect journal before restoring code/manifest; do not restore the database blindly.";exit 1;fi
echo "Backup: $BACKUP"
echo 'New modes stopped. Existing enabled flags retained. Choose compound mode on stopped flat MAIN accounts before starting.'
