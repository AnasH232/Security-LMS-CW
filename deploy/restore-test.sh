#!/usr/bin/env bash
set -euo pipefail
umask 077

archive=${1:?Pass the encrypted backup path}
upload_dir=${2:?Pass an empty isolated upload directory}
: "${PGSERVICE:?Set the isolated restore database service}"
: "${GNUPGHOME:?Set the private GPG home}"

query() {
    psql -X -w -At -v ON_ERROR_STOP=1 -c "$1"
}

if [[ "$(query 'SELECT current_database()')" != securelms_restore ]] ||
   [[ "$(query "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")" != 0 ]]; then
    printf '%s\n' 'Restore requires an empty database named securelms_restore.' >&2
    exit 1
fi
if [[ ! -d "$upload_dir" || -L "$upload_dir" || "$(stat -c '%a' "$upload_dir")" != 700 ]] ||
   [[ -n "$(find "$upload_dir" -mindepth 1 -print -quit)" ]]; then
    printf '%s\n' 'Restore requires an empty, private upload directory.' >&2
    exit 1
fi

temporary=$(mktemp -d)
trap 'rm -rf -- "$temporary"' EXIT
gpg --batch --decrypt --output "$temporary/backup.tar" "$archive"
tar -tf "$temporary/backup.tar" > "$temporary/members"
mkdir "$temporary/uploads"
while IFS= read -r name; do
    case "$name" in
        database.dump|./) continue ;;
    esac
    if [[ ! "$name" =~ ^\./[0-9a-f]{64}$ ]]; then
        printf '%s\n' 'Unexpected backup file name.' >&2
        exit 1
    fi
    tar -xOf "$temporary/backup.tar" "$name" > "$temporary/uploads/${name#./}"
    test -s "$temporary/uploads/${name#./}"
done < "$temporary/members"

tar -xOf "$temporary/backup.tar" database.dump > "$temporary/database.dump"
pg_restore -w --dbname="service=$PGSERVICE" --exit-on-error --single-transaction --no-owner --no-privileges "$temporary/database.dump"
find "$temporary/uploads" -type f -exec cp -t "$upload_dir" -- {} +
printf 'Isolated database and uploads restored.\n'
