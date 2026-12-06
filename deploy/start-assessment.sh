#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ $# != 1 || $EUID == 0 ]]; then
    echo "Run as your Ubuntu user: bash deploy/start-assessment.sh /path/to/private/credentials.json" >&2
    exit 1
fi
credentials=$(realpath -e -- "$1")
cd "$(dirname "$0")/.."
project=$PWD
python=$(command -v python)
nginx=$(command -v nginx)
cloudflared=$(command -v cloudflared)
pg=$(pg_config --bindir)

runtime=$(mktemp -d /tmp/securelms-assessment.XXXXXXXX)
pids=()
cleanup() {
    if (("${#pids[@]}")); then
        kill "${pids[@]}" 2>/dev/null || true
        wait "${pids[@]}" 2>/dev/null || true
    fi
    "$pg/pg_ctl" -D "$runtime/db" -m fast -w stop >/dev/null 2>&1 || true
    rm -rf -- "$runtime"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

"$python" - "${credentials}" <<'PY' | openssl passwd -6 -stdin | sed 's/^/tunnel:/' > "$runtime/gate.htpasswd"
import sys

from app.demo import read_credentials
from app.seed import SeedError

try:
    print(read_credentials(sys.argv[1])["tunnel"])
except SeedError as error:
    sys.exit(str(error))
PY

"$pg/initdb" -D "$runtime/db" --auth-local=peer --auth-host=scram-sha-256 --no-sync > "$runtime/init.log"
"$pg/pg_ctl" -D "$runtime/db" -l "$runtime/postgres.log" \
    -o "-c listen_addresses='' -k $runtime -p 5432" -w start >/dev/null
unset PGSERVICE PGSERVICEFILE PGOPTIONS
"$pg/createdb" -h "$runtime" -p 5432 -U "$(id -un)" securelms_demo
export SECURELMS_ENV=development SECURELMS_UPLOAD_DIR="$runtime/uploads"
export SECURELMS_DATABASE_URL="postgresql+psycopg:///securelms_demo?host=$runtime&port=5432"
export SECURELMS_SECRET_KEY="$(openssl rand -hex 32)"
mkdir "$SECURELMS_UPLOAD_DIR"
"$python" -m flask --app wsgi db upgrade
"$python" -m flask --app wsgi seed-assessment-demo --credentials "$credentials"

printf 'ingress:\n  - service: unix:%s/gate.sock\n' "$runtime" > "$runtime/tunnel.yml"
env -i PATH="$PATH" HOME="$runtime" "$cloudflared" tunnel --no-autoupdate \
    --config "$runtime/tunnel.yml" --url http://127.0.0.1:0 > "$runtime/tunnel.log" 2>&1 &
pids+=("$!")
url=
for attempt in {1..40}; do
    kill -0 "${pids[0]}" 2>/dev/null || break
    url=$(sed -nE 's|.*(https://[a-z0-9-]+\.trycloudflare\.com).*|\1|p' "$runtime/tunnel.log" | head -n 1)
    [[ -z $url ]] || break
    sleep 1
done
if [[ ! $url =~ ^https://[a-z0-9-]+\.trycloudflare\.com$ ]]; then
    tail -n 5 "$runtime/tunnel.log" >&2
    echo "Cloudflare could not start a Quick Tunnel. Check the VM's internet connection." >&2
    exit 1
fi

export SECURELMS_ENV=production SECURELMS_HTTPS_HOST="${url#https://}" SECURELMS_TRUST_LOOPBACK_PROXY=1
"$python" -m gunicorn --bind 127.0.0.1:0 --workers 1 --no-control-socket \
    --forwarded-allow-ips= wsgi:app > "$runtime/app.log" 2>&1 &
pids+=("$!")
port=
for attempt in {1..40}; do
    kill -0 "${pids[1]}" 2>/dev/null || break
    port=$(sed -nE 's/.*Listening at: http:\/\/127\.0\.0\.1:([0-9]+).*/\1/p' "$runtime/app.log")
    [[ -z $port ]] || break
    sleep 0.25
done
if [[ ! $port =~ ^[0-9]+$ ]]; then
    echo "Gunicorn could not start the demo app." >&2
    exit 1
fi

sed -e "s|unix:gate.sock|unix:$runtime/gate.sock|" -e "s/APP_PORT/$port/" \
    "$project/deploy/assessment-nginx.conf" > "$runtime/nginx.conf"
"$nginx" -t -p "$runtime/" -c nginx.conf
"$nginx" -p "$runtime/" -c nginx.conf &
pids+=("$!")

for attempt in {1..20}; do
    status=$(curl -s --unix-socket "$runtime/gate.sock" --max-time 2 \
        -H 'X-Forwarded-Proto: https' -o /dev/null -w '%{http_code}' http://localhost/login || true)
    if [[ $status == 401 ]]; then
        printf '\nAssessment link: %s/login\nBrowser username: tunnel\nCredentials file: %s\nPress Ctrl+C to stop.\n' "$url" "$credentials"
        wait -n "${pids[@]}"
        exit
    fi
    sleep 0.5
done
echo "The assessment password gate did not start." >&2
exit 1
