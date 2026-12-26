#!/usr/bin/env bash
# Run against the local Studio API container. Only uniquely named test DBs are created and dropped.
set -euo pipefail
ids=$(docker ps --filter label=com.docker.compose.service=api --format '{{.ID}} {{.Ports}}' | awk '/:18001->/ {print $1}')
count=$(printf '%s' "$ids" | awk 'NF {n++} END {print n+0}')
if [ "$count" -ne 1 ]; then
  echo "Expected one running Studio API on port 18001." >&2
  exit 1
fi
health=$(curl -fsS http://127.0.0.1:18001/api/health)
printf '%s' "$health" | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d.get("service")=="reconcilex-studio" and d.get("version")=="2.7.1" else "Expected Studio 2.7.1")'
docker exec "$ids" python -c '
import os, runpy
from sqlalchemy.engine import make_url
url = make_url(os.environ["DATABASE_URL"])
os.environ["RECON_TEST_ADMIN_URL"] = url.set(database="postgres").render_as_string(hide_password=False)
runpy.run_path("tools/check_postgres.py", run_name="__main__")
'
