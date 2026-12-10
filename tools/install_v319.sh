#!/usr/bin/env bash
# Run explicitly as root from a STAGED V1.3.19 package, never from the live server/ directory.
set -euo pipefail
STAGE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVER="${LIGHTERBOT_SERVER_DIR:-/opt/LighterBot_Ubuntu/server}"
DATA="${LIGHTERBOT_DATA_DIR:-/var/lib/private/lighterbot}"
DB="$DATA/lighterbot.sqlite3"
SERVICE=lighterbot
URL=http://127.0.0.1:8001
BACKUP="/root/lighterbot-v319-backup-$(date +%Y%m%d-%H%M%S)"
TMP=$(mktemp); trap 'rm -f "$TMP"' EXIT
[[ $(id -u) == 0 ]] || { echo 'Run with sudo.' >&2; exit 1; }
[[ -f "$DB" && -f "$SERVER/storage.py" && -f "$STAGE/server/v319.py" && -f "$STAGE/server/registry_v319.json" ]] || { echo 'Missing database, existing storage.py or staged files; no update made.' >&2; exit 1; }
[[ "$(realpath "$STAGE/server")" != "$(realpath "$SERVER")" ]] || { echo 'Upload to a separate staging folder first, not the live server directory.' >&2; exit 1; }
[[ ! -e "$DATA/active_v319.json" ]] || { echo 'V1.3.19 manifest already exists. Refusing to repeat migration.' >&2; exit 1; }
# If stopped, verify that restarting the OLD service cannot open new positions.
if ! systemctl is-active --quiet "$SERVICE"; then
 python3 - "$DB" "$STAGE/server/registry_v319.json" <<'PY'
import sys,sqlite3,json,pathlib
p=pathlib.Path(sys.argv[1]);modes=set(json.load(open(sys.argv[2]))['legacy_modes'])
with sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True) as db:
    states={m:json.loads(p) for m,p in db.execute('select mode,payload from state')}
if not modes<=states.keys():raise SystemExit('Missing legacy accounts; no automatic startup.')
if any(states[m].get('enabled') for m in modes):raise SystemExit('Old service has enabled accounts; stop these safely using the old UI before upgrade.')
PY
 echo 'Starting OLD paper service only to drain its pending exits.'
 systemctl start "$SERVICE"
fi
for i in {1..30}; do if curl -fsS --max-time 8 "$URL/status" > "$TMP"; then break; fi; sleep 2; done
python3 - "$TMP" <<'PY'
import json,sys
s=json.load(open(sys.argv[1]));assert s['paper_only'] is True and s['version']=='1.3.18-trend-268' and len(s['accounts'])==268, 'Expected old V1.3.18 Trend 268 paper service; no update made'
PY
curl -fsS --max-time 30 -X POST "$URL/paper/group/all/close" >/dev/null
flat=0
for i in {1..90}; do
 if curl -fsS --max-time 8 "$URL/status" > "$TMP"; then
  if python3 - "$TMP" <<'PY'
import json,sys
s=json.load(open(sys.argv[1]));a=s['accounts'];n=sum(bool(x.get('position') or x.get('pending') or x.get('enabled')) for x in a)
print('Accounts still enabled/open/pending:',n);sys.exit(n!=0)
PY
  then flat=1;break;fi
 fi
 sleep 2
done
[[ $flat == 1 ]] || { echo 'Not flat. Old service remains running with close requests. Check /analytics/pending; rerun when flat.' >&2;exit 1; }
systemctl stop "$SERVICE"
if systemctl is-active --quiet "$SERVICE"; then echo 'Service did not stop; refusing migration.' >&2;exit 1;fi
# Check durable state, not just HTTP snapshot, before touching files.
python3 "$STAGE/server/upgrade_v319.py" "$DB"
mkdir -p "$BACKUP/server"
python3 - "$DB" "$BACKUP/lighterbot.sqlite3" <<'PY'
import sqlite3,sys,pathlib,shutil
src=pathlib.Path(sys.argv[1]);dest=pathlib.Path(sys.argv[2]);needed=src.stat().st_size*1.2
if shutil.disk_usage(dest.parent).free<needed:raise SystemExit('Not enough disk for verified SQLite backup; service is stopped, files unchanged.')
with sqlite3.connect(src.resolve().as_uri()+'?mode=ro',uri=True) as a,sqlite3.connect(dest) as b:
    a.backup(b)
    if b.execute('pragma quick_check').fetchone()[0]!='ok':raise SystemExit('SQLite backup quick_check failed.')
PY
# Preserve only files being replaced, including the manual dashboard. storage.py is untouched.
for f in "$STAGE/server/"*; do
 [[ -f "$f" ]] || continue
 name=$(basename "$f")
 [[ "$name" != storage.py ]] || { echo 'Unexpected storage.py in package';exit 1; }
 if [[ -f "$SERVER/$name" ]]; then cp -p "$SERVER/$name" "$BACKUP/server/$name";fi
done
python3 "$STAGE/server/upgrade_v319.py" "$DB" --apply
for f in "$STAGE/server/"*; do [[ -f "$f" ]] || continue; install -m 0644 "$f" "$SERVER/$(basename "$f")"; done
systemctl start "$SERVICE"
for i in {1..30}; do if curl -fsS --max-time 8 "$URL/status" > "$TMP"; then break;fi;sleep 2;done
python3 - "$TMP" "$DATA/active_v319.json" <<'PY'
import json,sys
s=json.load(open(sys.argv[1]));m=json.load(open(sys.argv[2]));a=s['accounts'];assert s['version']=='1.3.19-secure-combined' and s['paper_only'];assert len(a)==m['total'];assert not any(x['enabled'] or x['position'] or x['pending'] for x in a)
print('Verified:',s['version'],'accounts:',len(a),'all stopped and flat')
PY
echo "Backup: $BACKUP"
echo 'All strategies remain stopped. Check /status and /performance before manually starting a group.'
