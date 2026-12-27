#!/bin/bash
# Install only. No service start or changes to existing paper data.
set -euo pipefail
cd "$(dirname "$0")"
if [[ "${1:-}" == '--check' ]];then exec bash CHECK.sh;fi
[[ $# == 0 ]] || { echo 'Usage: bash INSTALL.sh [--check]';exit 2; }
repo=/opt/LighterBot_Ubuntu
dest="$repo/paper335"
py="$repo/.venv/bin/python"
unit=lighterbot.service
dir=/etc/systemd/system/lighterbot.service.d
prev="$dir/90-paper334.conf"
conf="$dir/91-paper335.conf"
[[ $EUID -eq 0 && -x "$py" && -f "$repo/server/app.py" && -f "$prev" ]] || { echo 'Need root, existing Ubuntu install/venv and paper334 drop-in; no change.';exit 1; }
[[ -f /var/lib/private/lighterbot334/paper334/lighterbot.sqlite3 || -f /var/lib/lighterbot334/paper334/lighterbot.sqlite3 ]] || { echo 'Cannot find existing paper334 DB; no change.';exit 1; }
[[ $(systemctl show -p LoadState --value "$unit") == loaded && $(systemctl show -p ActiveState --value "$unit") == inactive ]] || { echo 'Existing service is not loaded/inactive. Stop manually first; no change.';exit 1; }
[[ $(systemctl show -p ExecStart --value "$unit") == *"$repo/paper334/server/run334.py"* ]] || { echo 'Expected current paper334 launch not found; no change.';exit 1; }
[[ $(systemctl show -p StateDirectory --value "$unit") == lighterbot334 ]] || { echo 'Unexpected old StateDirectory; no change.';exit 1; }
[[ ! -e "$dest" && ! -e "$conf" && ! -e /var/lib/private/lighterbot335 && ! -e /var/lib/lighterbot335 && ! -L /var/lib/lighterbot335 ]] || { echo 'paper335 already exists; no overwrite. Inspect before continuing.';exit 1; }
sha256sum --quiet -c SHA256SUMS
echo 'Verifying the complete paper cohort with offline temporary storage...'
OPENBLAS_NUM_THREADS=1 NUMBA_DISABLE_JIT=1 "$py" -E check335.py
# Stage a new directory. Neither old code nor any old DB is touched.
stage=$(mktemp -d "$repo/.paper335.stage.XXXXXXXX")
trap 'if [[ -n "${stage:-}" && -d "$stage" ]];then rm -r -- "$stage";fi' EXIT
install -d -m755 "$stage/server"
install -m644 server/*.py server/*.html server/*.json server/requirements.txt "$stage/server/"
chmod 755 "$stage"
mv -T -- "$stage" "$dest";stage=''
install -m644 paper335.conf "$conf"
systemctl daemon-reload
[[ $(systemctl show -p ExecStart --value "$unit") == *"$dest/server/run335.py"* && $(systemctl show -p StateDirectory --value "$unit") == lighterbot335 ]] || { echo 'Unexpected systemd configuration. Service remains stopped; use ROLLBACK.sh.';exit 1; }
echo 'PAPER 335 installed, not started. 334 files and DB intact.'
echo 'Next: bash START.sh'
