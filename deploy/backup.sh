#!/usr/bin/env bash
set -euo pipefail
umask 077

: "${SECURELMS_BACKUP_DIR:?Set the private backup directory}"
: "${SECURELMS_UPLOAD_DIR:?Set the private upload directory}"
: "${SECURELMS_BACKUP_RECIPIENT:?Set the GPG encryption key fingerprint}"
: "${PGSERVICE:?Set the read-only backup database service}"
: "${GNUPGHOME:?Set the private GPG home}"

working_dir=$(mktemp -d "$SECURELMS_BACKUP_DIR/.backup.XXXXXX")
trap 'rm -rf -- "$working_dir"' EXIT
pg_dump -w --format=custom --file="$working_dir/database.dump"
stamp=$(date -u +%Y%m%dT%H%M%SZ)
archive="$working_dir/securelms-$stamp.tar.gpg"

tar -cf - -C "$working_dir" database.dump -C "$SECURELMS_UPLOAD_DIR" . |
    gpg --batch --yes --trust-model always --encrypt --recipient "$SECURELMS_BACKUP_RECIPIENT" --output "$archive"

mv -- "$archive" "$SECURELMS_BACKUP_DIR/"
find "$SECURELMS_BACKUP_DIR" -maxdepth 1 -type f -name 'securelms-*.tar.gpg' -mtime +6 -delete
printf 'Encrypted database and upload backup created.\n'
