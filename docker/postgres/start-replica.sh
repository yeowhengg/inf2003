#!/bin/sh
# Start the streaming standby. Arguments are the server command shared with the
# primary in compose.yaml, so both nodes always run with the same settings.
set -eu

: "${PGDATA:?PGDATA is required}"
: "${PGPASSWORD:?Replication password is required}"

SLOT=wiki_replica
PRIMARY="host=postgres-primary user=replicator connect_timeout=10"

if [ "$(id -u)" = "0" ]; then
    mkdir -p "$(dirname "$PGDATA")"
    chown postgres:postgres "$(dirname "$PGDATA")"
    exec gosu postgres sh "$0" "$@"
fi

primary_sql() {
    psql "$PRIMARY dbname=postgres" -XAtq -v ON_ERROR_STOP=1 -c "$1"
}

# Keep an unusable copy instead of deleting it, then reclone below.
set_aside() {
    stale="$(dirname "$PGDATA")/stale-replica-$(date +%Y%m%d%H%M%S)"
    echo "$1 Keeping the old copy at $stale and recloning from the primary." >&2
    mv "$PGDATA" "$stale"
}

if [ -s "$PGDATA/PG_VERSION" ]; then
    if [ ! -f "$PGDATA/standby.signal" ]; then
        echo "Existing replica is not a standby; refusing to start a second writable primary." >&2
        exit 1
    fi
    # A standby can only follow the primary it was cloned from, and only while
    # the slot still holds the WAL it needs. If the primary is unreachable, start
    # anyway; the WAL receiver keeps retrying.
    if state=$(primary_sql "SELECT (SELECT system_identifier FROM pg_control_system())
            || ' ' || coalesce((SELECT wal_status FROM pg_replication_slots
                                WHERE slot_name = '$SLOT'), 'missing')"); then
        primary_id=${state% *}
        slot_status=${state#* }
        local_id=$(pg_controldata "$PGDATA" | sed -n 's/^Database system identifier: *//p')
        if [ "$primary_id" != "$local_id" ]; then
            set_aside "The primary was re-initialised (system identifier $local_id -> $primary_id)."
        elif [ "$slot_status" = lost ]; then
            set_aside "Slot $SLOT lost WAL this standby still needed."
        fi
    else
        echo "Primary unreachable; starting the existing standby and retrying WAL streaming." >&2
    fi
fi

if [ ! -s "$PGDATA/PG_VERSION" ]; then
    # Never clear an existing database, even after an interrupted bootstrap.
    if [ -d "$PGDATA" ]; then
        rmdir "$PGDATA" || {
            echo "Replica data directory is not empty; refusing to overwrite it." >&2
            exit 1
        }
    fi
    # A lost slot cannot seed a new clone; replace it with a fresh one.
    primary_sql "SELECT pg_drop_replication_slot(slot_name) FROM pg_replication_slots
                 WHERE slot_name = '$SLOT' AND wal_status = 'lost'" >/dev/null
    primary_sql "SELECT pg_create_physical_replication_slot('$SLOT')
                 WHERE NOT EXISTS (SELECT FROM pg_replication_slots WHERE slot_name = '$SLOT')" >/dev/null
    staging=$(mktemp -d "$(dirname "$PGDATA")/.replica-seed.XXXXXX")
    trap 'rm -rf "$staging"' EXIT
    trap 'exit 1' HUP INT TERM
    pg_basebackup \
        --dbname="$PRIMARY application_name=postgres-replica" \
        --pgdata="$staging" \
        --wal-method=stream \
        --write-recovery-conf \
        --slot="$SLOT" \
        --checkpoint=fast \
        --progress
    mv "$staging" "$PGDATA"
    trap - EXIT HUP INT TERM
fi

exec "$@"
