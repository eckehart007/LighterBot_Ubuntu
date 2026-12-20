#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
conf=/etc/systemd/system/lighterbot.service.d/90-paper334.conf
cmp -s "$conf" paper334.conf || { echo 'Different or missing drop-in. No change.'; exit 1; }
systemctl stop lighterbot.service
rm -- "$conf"
systemctl daemon-reload
echo 'Previous configuration restored. Service left stopped. Both datasets retained.'
