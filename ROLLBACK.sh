#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
conf=/etc/systemd/system/lighterbot.service.d/91-paper335.conf
[[ $EUID -eq 0 ]] || { echo 'Need root. No change.';exit 1; }
cmp -s "$conf" paper335.conf || { echo 'Different or missing 335 drop-in. No change.';exit 1; }
[[ $(systemctl show -p ExecStart --value lighterbot.service) == *'/opt/LighterBot_Ubuntu/paper335/server/run335.py'* ]] || { echo 'Wrong loaded service definition. No change.';exit 1; }
systemctl stop lighterbot.service
rm -- "$conf"
systemctl daemon-reload
echo '334 definition restored; service left stopped. All 334 and 335 files and DBs retained.'
