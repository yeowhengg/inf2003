#!/bin/sh
# Restart this Compose project's unhealthy containers. Docker restarts a container
# only when its process exits, so one that hangs would otherwise stay unhealthy.
#
# Containers opt in with the label watchdog.restart=true. A second label,
# watchdog.requires=<service>, names a service that must be healthy first: the
# container is then restarted only if it is still unhealthy GRACE seconds later.
set -u

: "${PROJECT:?PROJECT is required}"
INTERVAL=${INTERVAL:-5}
GRACE=${GRACE:-20}
project="label=com.docker.compose.project=$PROJECT"

service_healthy() {
    [ -n "$(docker ps -q --filter "$project" --filter health=healthy \
        --filter "label=com.docker.compose.service=$1")" ]
}

unhealthy() {
    [ "$(docker inspect --format '{{.State.Health.Status}}' "$1" 2>/dev/null)" = unhealthy ]
}

while sleep "$INTERVAL"; do
    docker ps --filter "$project" --filter label=watchdog.restart=true \
        --filter health=unhealthy \
        --format '{{.ID}} {{.Names}} {{.Label "watchdog.requires"}}' |
    while read -r id name requires; do
        if [ -n "$requires" ]; then
            service_healthy "$requires" || continue
            sleep "$GRACE"
            service_healthy "$requires" && unhealthy "$id" || continue
        fi
        echo "Restarting unhealthy container $name."
        docker restart "$id" >/dev/null
    done
done
