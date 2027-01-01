#!/bin/bash
# Additive paper-only 21RISK upgrade on the existing 21D deployment.
set -euo pipefail
cd "$(dirname "$0")"
repo=/opt/LighterBot_Ubuntu; dest="$repo/paper335"; py="$repo/.venv/bin/python"; unit=lighterbot.service
conf=/etc/systemd/system/lighterbot.service.d/97-paper335m21risk.conf
prev=/etc/systemd/system/lighterbot.service.d/96-paper335m21d.conf
[[ "$(pwd -P)" == "$repo" && $EUID -eq 0 && -x "$py" && -f "$prev" && ! -e "$conf" ]] || { echo 'Wrong/previously upgraded install. No changes.'; exit 1; }
exec 9>/run/lock/lighterbot335m21risk-upgrade.lock;flock -n 9
[[ $(systemctl show -p LoadState --value "$unit") == loaded && $(systemctl show -p ExecStart --value "$unit") == *"$dest/server/run335.py"* && $(systemctl show -p StateDirectory --value "$unit") == lighterbot335 ]] || { echo 'Unexpected paper service definition; no changes';exit 1; }
state=/var/lib/private/lighterbot335/paper335
[[ -f "$state/lighterbot.sqlite3" ]] || state=/var/lib/lighterbot335/paper335
[[ -f "$state/lighterbot.sqlite3" && -f "$state/active_strategies.json" ]] || { echo 'Missing existing V335 DB/manifest; no changes';exit 1; }
sha256sum --quiet -c SHA256SUMS
(cd "$dest";sha256sum --quiet -c "$repo/M21RISK_BASE_SHA256SUMS")
LIGHTERBOT_V335=1 LIGHTERBOT_KL=1 LIGHTERBOT_BEST8=1 LIGHTERBOT_SL20=1 LIGHTERBOT_M21C=1 LIGHTERBOT_M21D=1 LIGHTERBOT_M21RISK=0 "$py" -E - "$state" <<'PY'
import sys,json
from pathlib import Path
sys.path.insert(0,str(Path('server').resolve()))
import study335 as s
m=json.loads((Path(sys.argv[1])/'active_strategies.json').read_text())
assert m['schema']==1 and len(m['active_modes'])==76 and set(m['active_modes'])==s.ORIGINAL_IDS|set(s.KL_NEW_IDS)|set(s.BEST8_IDS)|set(s.SL20_IDS)|set(s.M21C_IDS)|set(s.M21D_IDS),'Unexpected account inventory'
PY
spacecheck(){ local db="$state/lighterbot.sqlite3" n w free; n=$(stat -c %s "$db");w=0;[[ ! -f "$db-wal" ]] || w=$(stat -c %s "$db-wal");free=$(df -PB1 /root | awk 'NR==2{print $4}');((free>n+w+536870912)) || { echo 'Insufficient space for verified backup; no DB deletion.';return 1; }; }
spacecheck
echo 'Testing existing 21D and new 21RISK offline before stopping service...'
env -u LIGHTERBOT_M21RISK OPENBLAS_NUM_THREADS=1 "$py" -E check_m21d335.py
env -u LIGHTERBOT_M21RISK OPENBLAS_NUM_THREADS=1 "$py" -E check_m21risk335.py
echo 'Tests PASS; stopping paper service for verified backup.'
trap 'echo "Upgrade interrupted. Preserve database and backup; inspect service state. Do not reset." >&2' ERR
systemctl stop "$unit"
[[ $(systemctl show -p ActiveState --value "$unit") == inactive ]]
spacecheck
umask 077;backup=$(mktemp -d /root/paper335-before-m21risk.XXXXXXXX)
echo "Backup: $backup"
cp -p "$state/active_strategies.json" "$backup/"
[[ ! -f "$state/adaptive38_shadow.json" ]] || cp -p "$state/adaptive38_shadow.json" "$backup/"
mkdir "$backup/server";cp -p "$dest/server/"{app.py,study335.py} "$backup/server/"
"$py" -E - "$state/lighterbot.sqlite3" "$backup/lighterbot.sqlite3" <<'PY'
import sqlite3,sys
from pathlib import Path
from contextlib import closing
src,dst=map(Path,sys.argv[1:])
assert not dst.exists()
with closing(sqlite3.connect(src.resolve().as_uri()+'?mode=ro',uri=True)) as a,closing(sqlite3.connect(dst)) as b:
 a.backup(b);b.commit()
 assert b.execute('PRAGMA quick_check').fetchall()==[('ok',)]
 for table in ('state','trades','candles'):
  assert a.execute('SELECT count(*) FROM '+table).fetchone()==b.execute('SELECT count(*) FROM '+table).fetchone()
 print('Verified backup',dst,'size',dst.stat().st_size)
PY
install -m644 server/{app.py,study335.py} "$dest/server/"
install -m644 paper335m21risk.conf "$conf"
systemctl daemon-reload
[[ $(systemctl show -p ExecStart --value "$unit") == *"$dest/server/run335.py"* && $(systemctl show -p StateDirectory --value "$unit") == lighterbot335 ]]
echo 'Verified backup and 21RISK installed. Run bash START_M21RISK.sh.'
