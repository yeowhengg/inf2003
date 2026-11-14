#!/bin/sh
set -eu

: "${PGDATA:?PGDATA is required}"
: "${PGPASSWORD:?Replication password is required}"

if [ "$(id -u)" = "0" ]; then
    mkdir -p "$(dirname "$PGDATA")"
    chown postgres:postgres "$(dirname "$PGDATA")"
    exec gosu postgres sh "$0"
fi

if [ ! -s "$PGDATA/PG_VERSION" ]; then
    # Never clear an existing database, even after an interrupted bootstrap.
    if [ -d "$PGDATA" ]; then
        rmdir "$PGDATA" || {
            echo "Replica data directory is not empty; refusing to overwrite it." >&2
            exit 1
        }
    fi
    staging=$(mktemp -d "$(dirname "$PGDATA")/.replica-seed.XXXXXX")
    trap 'rm -rf "$staging"' EXIT
    trap 'exit 1' HUP INT TERM
    pg_basebackup \
        --dbname="host=postgres-primary user=replicator application_name=postgres-replica connect_timeout=10" \
        --pgdata="$staging" \
        --wal-method=stream \
        --write-recovery-conf \
        --slot=wiki_replica \
        --checkpoint=fast \
        --progress
    mv "$staging" "$PGDATA"
    trap - EXIT HUP INT TERM
fi

if [ ! -f "$PGDATA/standby.signal" ]; then
    echo "Existing replica is not a standby; refusing to start a second writable primary." >&2
    exit 1
fi

exec postgres -c hot_standby=on
