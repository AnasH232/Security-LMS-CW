#!/usr/bin/env bash
set -euo pipefail

exec 9>/run/lock/securelms-backup.lock
flock -n 9
if systemctl is-active --quiet securelms.service; then
    trap 'systemctl start securelms.service' EXIT
    systemctl stop securelms.service
fi
"$(dirname "$0")/backup.sh"
