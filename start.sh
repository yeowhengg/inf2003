#!/usr/bin/env bash
# Start the Disease Wiki in Docker. The data is imported on the first run.
#
#   ./start.sh
#
# Safe to run again at any time: existing data is kept.
set -euo pipefail
cd "$(dirname "$0")"

if ! docker info >/dev/null 2>&1; then
    echo "Docker is not running. Start Docker Desktop and try again." >&2
    exit 1
fi

exports="sql/disease_wiki.sql nosql/disease_wiki.observations.json"

# Unzip each export from sql.zip into its folder, unless it is already there.
# A failed unzip is removed, so that half an export is not kept and imported.
if [ -f sql.zip ]; then
    for export in $exports; do
        [ -f "$export" ] || unzip sql.zip "${export##*/}" -d "${export%/*}" ||
            rm -f "$export"
    done
fi

project=$(docker compose config | sed -n 's/^name: //p')
services=$(docker compose config --services)

# Remove containers of services this setup no longer has (the earlier replica
# setup), together with their unnamed volumes. Their named data volumes are kept.
docker ps --all --filter "label=com.docker.compose.project=$project" \
    --format '{{.ID}} {{.Label "com.docker.compose.service"}}' |
while read -r id service; do
    if ! grep -qx "$service" <<<"$services"; then
        docker rm --force --volumes "$id" >/dev/null
    fi
done

echo "Starting the databases..."
docker compose up -d --wait postgres mongo

# A record count from a running database; 0 if it has no data yet.
count() {
    docker compose exec -T "$@" 2>/dev/null | tail -n 1 | tr -d '[:space:]' || true
}
diseases=$(count postgres psql -U 2003 -d disease_wiki -Atc "SELECT count(*) FROM diseases")
observations=$(count mongo mongosh disease_wiki --quiet \
    --eval "print(db.observations.estimatedDocumentCount())")

if [ "${diseases:-0}" = 0 ] || [ "${observations:-0}" = 0 ]; then
    missing=""
    for export in $exports; do
        [ -f "$export" ] || missing="$missing  $export"$'\n'
    done
    if [ -n "$missing" ]; then
        printf 'The databases are empty and these exports are missing:\n%s' "$missing" >&2
        echo "They are unzipped from sql.zip in this folder. Restore it and run this again." >&2
        exit 1
    fi
    echo "Importing the exports (about a minute)..."
    docker compose stop backend >/dev/null 2>&1 || true
    docker compose run --rm --build data-import
fi

# Adds rules and views introduced after a database was first imported. Safe to
# repeat; it never changes records. A skipped rule does not stop the wiki.
echo "Checking the database rules..."
docker compose run --rm --build data-import python setup_db.py ||
    echo "Warning: some database rules were not added; see the messages above." >&2

echo "Starting the wiki..."
docker compose up -d --build --wait

echo
echo "Wiki: http://localhost:7777/wiki"

old=$(docker volume ls -q |
    grep -E "^${project}_(postgres-primary|postgres-replica|mongo[123])-data$" || true)
if [ -n "$old" ]; then
    echo
    echo "Volumes from the earlier replica setup are still here and no longer used."
    echo "To delete them, including any edits made in that setup:"
    echo "  docker volume rm" $old
fi
