#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
repo=/opt/LighterBot_Ubuntu
dest="$repo/paper334"
py="$repo/.venv/bin/python"
unit=lighterbot.service
conf=/etc/systemd/system/lighterbot.service.d/90-paper334.conf
[[ $EUID -eq 0 && -x "$py" && -f "$repo/server/app.py" && -f /var/lib/private/lighterbot/lighterbot.sqlite3 ]] || { echo 'Check root, existing LighterBot installation, venv and original DB'; exit 1; }
[[ $(systemctl show -p LoadState --value "$unit") == loaded ]] || exit 1
[[ $(systemctl show -p ActiveState --value "$unit") == inactive ]] || { echo 'Service already running or not stopped. No change.'; exit 1; }
[[ ! -e "$conf" && ! -e "$dest" && ! -e /var/lib/private/lighterbot334 && ! -e /var/lib/lighterbot334 ]] || { echo 'Existing paper334 files. No overwrite. See LOE_MIND.txt'; exit 1; }
[[ ! -e /etc/systemd/system/lighterbot.service.d/90-paper329.conf && ! -e /etc/systemd/system/lighterbot.service.d/90-paper330.conf && ! -e /etc/systemd/system/lighterbot.service.d/90-paper331.conf && ! -e /etc/systemd/system/lighterbot.service.d/90-paper332.conf && ! -e /etc/systemd/system/lighterbot.service.d/90-paper333.conf ]] || { echo "Use previous ROLLBACK.sh first"; exit 1; }
sha256sum --quiet -c SHA256SUMS
echo 'Checking paper accounts in temporary storage...'
OPENBLAS_NUM_THREADS=1 NUMBA_DISABLE_JIT=1 "$py" -E check334.py
install -d -m755 "$dest/server" "$(dirname "$conf")"
install -m644 server/*.py server/*.html server/*.json "$dest/server/"
install -m644 paper334.conf "$conf"
systemctl daemon-reload
if ! systemctl start "$unit"; then
    echo 'Start failed. Inspect journalctl -u lighterbot.service -n 40 and use ROLLBACK.sh if needed.'
    exit 1
fi
bash START.sh
