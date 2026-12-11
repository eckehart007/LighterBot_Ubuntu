#!/usr/bin/env bash
# Stage this package outside the live server/ directory. Never run on a live-money bot.
set -euo pipefail
STAGE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVER="${LIGHTERBOT_SERVER_DIR:-/opt/LighterBot_Ubuntu/server}"
DATA="${LIGHTERBOT_DATA_DIR:-/var/lib/private/lighterbot}"
DB="$DATA/lighterbot.sqlite3"; SERVICE=lighterbot; URL=http://127.0.0.1:8001
BACKUP="/root/lighterbot-v320-backup-$(date +%Y%m%d-%H%M%S)"
[[ $(id -u) == 0 && -f "$DB" && -f "$SERVER/storage.py" && -f "$DATA/active_v319.json" && -f "$STAGE/server/v320.py" ]] || { echo 'Missing old V1.3.19 installation, database, manifest, storage.py or staged package.' >&2; exit 1; }
[[ ! -e "$DATA/active_strategies.json" && "$(realpath "$STAGE/server")" != "$(realpath "$SERVER")" ]] || { echo 'Already migrated or staging path equals live path.' >&2; exit 1; }
mkdir -p "$BACKUP/server"
# Check disk BEFORE requesting any closures. Existing database may be large.
python3 - "$DB" "$BACKUP" <<'PY'
import sys,shutil,pathlib
p=pathlib.Path(sys.argv[1]);free=shutil.disk_usage(sys.argv[2]).free
if free < (p.stat().st_size+max(0,pathlib.Path(str(p)+'-wal').stat().st_size if pathlib.Path(str(p)+'-wal').exists() else 0))*1.3:raise SystemExit('Not enough backup disk space')
PY
# Require the old service to answer, including when a previous export stopped it.
# User must explicitly start the old paper service first in that case.
TMP="$BACKUP/status-before.json"
curl -fsS --max-time 15 "$URL/status" > "$TMP"
python3 - "$TMP" "$DATA/active_v319.json" "$STAGE/server/registry_v319.json" "$BACKUP/retired.txt" <<'PY'
import json,sys
s=json.load(open(sys.argv[1]));m=json.load(open(sys.argv[2]));r=json.load(open(sys.argv[3]));a=s['accounts'];ids={x['mode'] for x in a}
assert s['version']=='1.3.19-secure-combined' and s['paper_only'] is True,'Expected V1.3.19 PAPER ONLY'
assert ids==set(m['keep'])|set(r['new_modes']),'Actual active list differs from previous manifest'
ret=sorted(x for x in ids if x.startswith('v319_profit_depth_') and '_secure_' in x and '_secure_0' not in x)
assert len(ret)==60
open(sys.argv[4],'w').write('\n'.join(ret)+'\n')
print('Existing',len(ids),'retire',len(ret),'add 7; expected',len(ids)-60+7)
PY
# Only retire the 60 obsolete Secure Profit accounts. Retained accounts are not reset/closed.
while IFS= read -r mode; do curl -fsS --max-time 30 -X POST "$URL/paper/$mode/close" >/dev/null; done < "$BACKUP/retired.txt"
flat=0
for i in {1..90}; do
 if curl -fsS --max-time 10 "$URL/status" > "$BACKUP/status-drain.json"; then
  if python3 - "$BACKUP/status-drain.json" "$BACKUP/retired.txt" <<'PY'
import json,sys
r=set(open(sys.argv[2]).read().splitlines());a=[x for x in json.load(open(sys.argv[1]))['accounts'] if x['mode'] in r];assert len(a)==60
n=sum(bool(x['enabled'] or x['position'] or x['pending']) for x in a);print('Retired accounts not yet flat:',n);sys.exit(n!=0)
PY
  then flat=1;break;fi
 fi
 sleep 2
done
[[ $flat == 1 ]] || { echo 'Not flat: old service remains running. No code change. Check pending exits.'; exit 1; }
systemctl stop "$SERVICE"
if systemctl is-active --quiet "$SERVICE"; then echo 'Service did not stop';exit 1;fi
# Durable verification and full on-disk backup. History is never deleted.
python3 - "$DB" "$BACKUP" <<'PY'
import sys,pathlib,sqlite3,json
p=pathlib.Path(sys.argv[1]);b=pathlib.Path(sys.argv[2]);r=set((b/'retired.txt').read_text().splitlines())
with sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True) as src:
 s={m:json.loads(x) for m,x in src.execute('select mode,payload from state')}
 if not r<=s.keys() or any(s[m].get('enabled') or s[m].get('position') or s[m].get('pending') for m in r):raise SystemExit('Durable retired state not flat; old files unchanged.')
 with sqlite3.connect(b/'lighterbot.sqlite3') as dst:
  src.backup(dst)
  if dst.execute('pragma quick_check').fetchone()[0]!='ok':raise SystemExit('Backup failed quick_check')
PY
cp -p "$DATA/active_v319.json" "$BACKUP/"
# Do not replace storage.py or unrelated files. Existing dependencies remain.
for name in app.py paper.py depth.py v319.py session.py dashboard.html v320.py active_registry.py; do
 if [[ -f "$SERVER/$name" ]]; then cp -p "$SERVER/$name" "$BACKUP/server/$name";fi
 install -m 0644 "$STAGE/server/$name" "$SERVER/$name"
done
systemctl start "$SERVICE"
verified=0
for i in {1..30}; do
 if curl -fsS --max-time 10 "$URL/status" > "$BACKUP/status-after.json"; then
  if python3 - "$BACKUP/status-after.json" "$DATA/active_strategies.json" <<'PY'
import json,sys
s=json.load(open(sys.argv[1]));m=json.load(open(sys.argv[2]));a=s['accounts'];assert s['version']=='1.3.20-profit-reserve' and s['paper_only'] is True;assert {x['mode'] for x in a}==set(m['active_modes']);n=[x for x in a if x['mode'].startswith('v320_')];assert len(n)==7 and all(not x['enabled'] and not x['position'] for x in n)
print('Verified',s['version'],len(a),'accounts; seven new accounts stopped');print('Retained accounts enabled:',sum(x['enabled'] for x in a))
PY
  then verified=1;break;fi
 fi
 sleep 2
done
if [[ $verified != 1 ]]; then systemctl stop "$SERVICE";echo "Startup check failed; service stopped. Backup: $BACKUP. Inspect logs before attempting rollback; never restore DB blindly.";exit 1;fi
echo "Backup: $BACKUP"
echo 'New modes are stopped. Use dashboard/WinForms Start for selected modes, or Start All after checking feed and warmup. No reset.'
