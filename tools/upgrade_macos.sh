#!/usr/bin/env bash
# Upgrade the running Studio project, preserving its existing database volume.
set -euo pipefail
ids=$(docker ps --filter label=com.docker.compose.service=api --format '{{.ID}} {{.Ports}}' | awk '/:18001->/ {print $1}')
count=$(printf '%s' "$ids" | awk 'NF {n++} END {print n+0}')
if [ "$count" -ne 1 ]; then
  echo "Expected one running Compose API on port 18001. No changes made." >&2
  echo "Start your existing Studio project and try again." >&2
  exit 1
fi
health=$(curl -fsS http://127.0.0.1:18001/api/health)
if ! printf '%s' "$health" | python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin).get("service")=="reconcilex-studio" else 1)'; then
  echo "Port 18001 is not the expected Studio service. No changes made." >&2
  exit 1
fi
project=$(docker inspect --format '{{index .Config.Labels "com.docker.compose.project"}}' "$ids")
if ! [[ "$project" =~ ^[a-z0-9][a-z0-9_-]*$ ]]; then
  echo "Could not identify the existing Compose project. No changes made." >&2
  exit 1
fi
umask 077
backup=$(mktemp "$HOME/Downloads/reconcilex-before-2.7-XXXXXX")
echo "Backing up project $project"
docker compose -p "$project" exec -T db pg_dump -U reconcile -d reconcilex > "$backup"
if [ ! -s "$backup" ]; then
  echo "Backup is empty. Upgrade stopped." >&2
  exit 1
fi
echo "Backup saved to $backup"
docker compose -p "$project" up --build -d
for attempt in $(seq 1 60); do
  if health=$(curl -fsS http://127.0.0.1:18001/api/health 2>/dev/null) &&
     printf '%s' "$health" | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d.get("service")=="reconcilex-studio" and d.get("version")=="2.7.1" else 1)' 2>/dev/null; then
    echo "Studio 2.7.1 is healthy. Create local accounts with the commands in README.md."
    exit 0
  fi
  sleep 1
done
echo "Health check did not confirm 2.7.1. Check docker compose -p $project logs --tail=100 api worker db" >&2
exit 1
