#!/usr/bin/env bash
# Runs on the server (not on Windows) — see deploy/README.md for first-time setup. Safe to re-run:
# pulls main, rebuilds, restarts, and fails loudly (not silently) if the backend never comes up.
set -euo pipefail

cd "$(dirname "$0")"

COMPOSE="docker compose -f docker-compose.prod.yml --env-file deploy/.env.production"

echo "==> Pulling latest main"
git fetch origin
git switch main
git pull --ff-only origin main

echo "==> Building images"
$COMPOSE build

# Every app service is force-recreated from the image just built, so a rebuilt image can never sit
# unused behind an old container. The same $COMPOSE (file, env file, project name) does the build and
# every `up`. db is only ensured up (never recreated); caddy only needs to exist, its config is untouched.
echo "==> Making sure the database is up"
$COMPOSE up -d --wait db

echo "==> Recreating backend (runs migrate and collectstatic on start)"
$COMPOSE up -d --force-recreate --no-deps backend

echo "==> Waiting for the backend to report healthy"
for i in $(seq 1 30); do
  status=$(docker inspect -f '{{.State.Health.Status}}' "$($COMPOSE ps -q backend)" 2>/dev/null || echo "starting")
  if [ "$status" = "healthy" ]; then
    echo "Backend is healthy."
    break
  fi
  if [ "$i" -eq 30 ]; then
    echo "FAIL: backend did not become healthy in time (last status: $status)." >&2
    $COMPOSE logs --tail=100 backend
    exit 1
  fi
  sleep 2
done

# The worker waits for a healthy backend (migrated schema) above, then everything else is recreated.
echo "==> Recreating worker, web-app and landing"
$COMPOSE up -d --force-recreate --no-deps worker web-app landing

echo "==> Starting the rest (caddy)"
$COMPOSE up -d

echo "==> Checking admin static assets are served"
# Proves the whole chain end to end: entrypoint.sh's collectstatic (this build) -> the shared
# static_files volume -> Caddy's /static/* handle_path in deploy/Caddyfile, the same way a browser
# loading the admin login page at ADMIN_URL_PATH would.
status=$(curl -fsS -o /dev/null -w '%{http_code}' https://api.easykharcha.com/static/admin/css/base.css || echo "000")
if [ "$status" != "200" ]; then
  echo "FAIL: /static/admin/css/base.css returned $status, expected 200." >&2
  exit 1
fi
echo "Admin static assets OK (200)."

echo "==> AI worker status"
$COMPOSE ps worker
$COMPOSE logs --tail=20 worker

echo "==> Status"
$COMPOSE ps

# Fail loudly if any app service is still running something other than the image just built: compare
# the image ID each running container was created from with the ID its current tag points at.
echo "==> Verifying every app service runs the image just built"
stale=0
for svc in backend worker web-app landing; do
  case "$svc" in
    worker) image="easykharcha/backend:current" ;;
    *) image="easykharcha/${svc}:current" ;;
  esac
  want=$(docker image inspect -f '{{.Id}}' "$image" 2>/dev/null || echo "missing")
  cid=$($COMPOSE ps -q "$svc")
  have=$([ -n "$cid" ] && docker inspect -f '{{.Image}}' "$cid" 2>/dev/null || echo "not running")
  if [ "$want" = "missing" ] || [ "$have" != "$want" ]; then
    echo "FAIL: $svc is on image $have, expected $image ($want)." >&2
    stale=1
  else
    echo "OK:   $svc runs $image (${want#sha256:})" | cut -c1-80
  fi
done
if [ "$stale" -ne 0 ]; then
  echo "FAIL: at least one app service is not running the image just built." >&2
  exit 1
fi

echo "==> Pruning old images"
docker image prune -f
