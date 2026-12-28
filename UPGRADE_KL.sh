#!/bin/bash
# Additive paper upgrade. Run only on the existing V335 Ubuntu server.
set -euo pipefail
cd "$(dirname "$0")"
repo=/opt/LighterBot_Ubuntu; dest="$repo/paper335"; py="$repo/.venv/bin/python"; unit=lighterbot.service
conf=/etc/systemd/system/lighterbot.service.d/92-paper335kl.conf
prev=/etc/systemd/system/lighterbot.service.d/91-paper335.conf
[[ "$(pwd -P)" == "$repo" && $EUID -eq 0 && -x "$py" && -f "$prev" && ! -e "$conf" && ! -e "$dest/server/adaptive38.py" ]] || { echo 'Wrong/previously upgraded install. No changes.';exit 1; }
exec 9>/run/lock/lighterbot335kl-upgrade.lock;flock -n 9
[[ $(systemctl show -p LoadState --value "$unit") == loaded && $(systemctl show -p ExecStart --value "$unit") == *"$dest/server/run335.py"* && $(systemctl show -p StateDirectory --value "$unit") == lighterbot335 ]] || { echo 'Unexpected service definition; no changes';exit 1; }
state=/var/lib/private/lighterbot335/paper335
[[ -f "$state/lighterbot.sqlite3" ]] || state=/var/lib/lighterbot335/paper335
[[ -f "$state/lighterbot.sqlite3" && -f "$state/active_strategies.json" ]] || { echo 'Missing existing V335 DB/manifest; no changes';exit 1; }
sha256sum --quiet -c SHA256SUMS
(cd "$dest";sha256sum --quiet -c "$repo/BASE_SHA256SUMS")
"$py" -E - "$state" <<'PY'
import json,sys
from pathlib import Path
s=json.loads(Path('server/study335.json').read_text())
m=json.loads((Path(sys.argv[1])/'active_strategies.json').read_text())
ids=set(s['controls'])|set(s['tests'])
assert len(ids)==62 and m['schema']==1 and len(m['active_modes'])==62 and set(m['active_modes'])==ids,'Unexpected old account inventory'
PY
spacecheck(){ local db="$state/lighterbot.sqlite3" n w free; n=$(stat -c %s "$db");w=0;[[ ! -f "$db-wal" ]] || w=$(stat -c %s "$db-wal");free=$(df -PB1 /root | awk 'NR==2{print $4}');((free>n+w+536870912)) || { echo 'Insufficient free space for verified backup; no DB deletion.';return 1; }; }
spacecheck
echo 'Running offline tests BEFORE stopping the paper service...'
env -u LIGHTERBOT_KL OPENBLAS_NUM_THREADS=1 "$py" -E check335.py
env -u LIGHTERBOT_KL OPENBLAS_NUM_THREADS=1 "$py" -E check_shadow335.py
env -u LIGHTERBOT_KL OPENBLAS_NUM_THREADS=1 "$py" -E check_kl335.py
env -u LIGHTERBOT_KL OPENBLAS_NUM_THREADS=1 "$py" -E check_feed_kl335.py
echo 'All checks PASS. Stopping only the paper service, making verified database backup.'
trap 'echo "Upgrade interrupted. Preserve database and backup; inspect service state. Do not reset or delete." >&2' ERR
systemctl stop "$unit"
[[ $(systemctl show -p ActiveState --value "$unit") == inactive ]]
spacecheck
umask 077;backup=$(mktemp -d /root/paper335-before-kl.XXXXXXXX)
echo "Backup: $backup"
cp -p "$state/active_strategies.json" "$backup/"
cp -p "$prev" "$backup/"
mkdir "$backup/server";cp -p "$dest/server/"{app.py,study335.py,v321.py} "$backup/server/"
# Copy SQLite consistently from stopped service, including committed WAL pages.
"$py" -E - "$state/lighterbot.sqlite3" "$backup/lighterbot.sqlite3" <<'PY'
import sqlite3,sys
from pathlib import Path
from contextlib import closing
src,dst=map(Path,sys.argv[1:])
assert not dst.exists()
with closing(sqlite3.connect(src.resolve().as_uri()+'?mode=ro',uri=True)) as a,closing(sqlite3.connect(dst)) as b:
 a.backup(b);b.commit()
 assert b.execute('PRAGMA quick_check').fetchall()==[('ok',)],'Backup integrity check failed'
 assert a.execute('SELECT count(*) FROM trades').fetchone()==b.execute('SELECT count(*) FROM trades').fetchone()
 print('Verified backup',dst,'size',dst.stat().st_size)
PY
# Original runner/config, DB and all prior module files not listed are untouched.
install -m644 server/{app.py,study335.py,v321.py,adaptive38.py} "$dest/server/"
for f in app.py study335.py v321.py adaptive38.py;do cmp -s "server/$f" "$dest/server/$f";done
install -m644 paper335kl.conf "$conf"
systemctl daemon-reload
[[ $(systemctl show -p ExecStart --value "$unit") == *"$dest/server/run335.py"* && $(systemctl show -p StateDirectory --value "$unit") == lighterbot335 ]]
echo 'Verified backup and 7-account add-on installed. Service left stopped. Run bash START_KL.sh.'
