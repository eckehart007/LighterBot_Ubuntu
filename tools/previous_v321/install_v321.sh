#!/usr/bin/env bash
# Upgrade an existing V1.3.20 PAPER ONLY server, preserving all accounts/history.
set -euo pipefail
STAGE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVER="${LIGHTERBOT_SERVER_DIR:-/opt/LighterBot_Ubuntu/server}"
DATA="${LIGHTERBOT_DATA_DIR:-/var/lib/private/lighterbot}"
DB="$DATA/lighterbot.sqlite3"; SERVICE=lighterbot; URL=http://127.0.0.1:8001
BACKUP="/root/lighterbot-v321-backup-$(date +%Y%m%d-%H%M%S)"
FILES=(app.py active_registry.py session.py dashboard.html v321.py)
[[ $(id -u) == 0 && -f "$DB" && -f "$SERVER/storage.py" && -f "$DATA/active_strategies.json" && -f "$SERVER/v320.py" && -f "$STAGE/server/v321.py" ]] || { echo 'Missing V1.3.20 installation, database, manifest, storage.py or staged package.' >&2; exit 1; }
[[ "$(realpath "$STAGE/server")" != "$(realpath "$SERVER")" ]] || { echo 'Stage outside the live server directory.' >&2; exit 1; }
mkdir -p "$BACKUP/server"
curl -fsS --max-time 15 "$URL/status" > "$BACKUP/status-before.json"
python3 - "$BACKUP/status-before.json" "$DATA/active_strategies.json" "$DB" "$BACKUP" <<'PY'
import json,sys,shutil,pathlib
s=json.load(open(sys.argv[1]));m=json.load(open(sys.argv[2]));a=s['accounts']
assert s['version']=='1.3.20-profit-reserve' and s['paper_only'] is True,'Expected V1.3.20 PAPER ONLY'
assert set(m['active_modes'])=={x['mode'] for x in a} and not any(x['mode'].startswith('v321_') for x in a),'Manifest does not match old server'
p=pathlib.Path(sys.argv[3]);wal=pathlib.Path(str(p)+'-wal');need=p.stat().st_size+(wal.stat().st_size if wal.exists() else 0)
assert shutil.disk_usage(sys.argv[4]).free>need*1.3,'Not enough backup disk space'
print('Verified previous',s['version'],len(a),'accounts')
PY
for name in "${FILES[@]}"; do [[ -f "$STAGE/server/$name" ]] || { echo "Missing $name";exit 1; };done
# No manual close, reset, or prune. Service stop interrupts observations until restart.
systemctl stop "$SERVICE"
if systemctl is-active --quiet "$SERVICE"; then echo 'Service did not stop';exit 1;fi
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
 if [[ -f "$SERVER/$name" ]]; then cp -p "$SERVER/$name" "$BACKUP/server/$name";fi
 install -m 0644 "$STAGE/server/$name" "$SERVER/$name"
done
systemctl start "$SERVICE"
verified=0
for i in {1..30}; do
 if curl -fsS --max-time 10 "$URL/status" > "$BACKUP/status-after.json"; then
  if python3 - "$BACKUP/status-after.json" "$BACKUP/active_strategies.json" "$DATA/active_strategies.json" <<'PY'
import json,sys
s=json.load(open(sys.argv[1]));old=json.load(open(sys.argv[2]));new=json.load(open(sys.argv[3]));a=s['accounts'];before=set(old['active_modes']);after={x['mode'] for x in a};added=[x for x in a if x['mode'] not in before]
assert s['version']=='1.3.21-main-candidates' and s['paper_only'] is True
assert before<=after and after==set(new['active_modes']) and len(added)==16
assert all(x['mode'].startswith('v321_') and not x['enabled'] and not x['position'] and not x['pending'] for x in added)
assert sorted(x['main_rank'] for x in added if x.get('main_candidate'))==list(range(1,10))
print('Verified',len(a),'accounts; 16 new accounts stopped (9 MAIN).')
PY
  then verified=1;break;fi
 fi
 sleep 2
done
if [[ $verified != 1 ]]; then systemctl stop "$SERVICE";echo "Startup verification failed; service stopped. Backup: $BACKUP. Inspect journal before restoring code/manifest; do not restore the database blindly.";exit 1;fi
echo "Backup: $BACKUP"
echo 'New modes stopped. After verifying fresh data and warmup, use Start MAIN (or select accounts individually). Existing accounts not reset.'
