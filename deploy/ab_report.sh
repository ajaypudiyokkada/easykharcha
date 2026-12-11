#!/usr/bin/env bash
# Read-only A/B report for the landing page split (docs/ops/ab-test.md).
# Usage: deploy/ab_report.sh 2026-12-01 2026-12-31     (both days inclusive)
# Prints page views per variant (from the landing access log, "/" only, status 200, GET, health
# checks excluded) and businesses signed up per variant (from the database). It changes nothing.
set -euo pipefail

if [ "$#" -ne 2 ]; then
  echo "Usage: $0 FROM TO   (dates as YYYY-MM-DD, both inclusive)" >&2
  exit 2
fi
FROM="$1"
TO="$2"
for d in "$FROM" "$TO"; do
  if ! [[ "$d" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]; then
    echo "Not a date: $d (use YYYY-MM-DD)" >&2
    exit 2
  fi
done

cd "$(dirname "$0")/.."
COMPOSE="docker compose -f docker-compose.prod.yml --env-file deploy/.env.production"

# Day after TO, so TO is included: --until is exclusive.
UNTIL=$(date -u -d "$TO + 1 day" +%Y-%m-%d)

echo "Landing page views, $FROM to $TO"
# Each line: "<timestamp> <ip> - [time] "GET / HTTP/1.1" 200 ... ab=a|b"
$COMPOSE logs --no-log-prefix --timestamps --since "${FROM}T00:00:00" --until "${UNTIL}T00:00:00" landing 2>/dev/null \
  | awk '
      $2 == "127.0.0.1" { next }
      /"GET \/(\?[^ ]*)? HTTP\/[0-9.]+" 200 / {
        if (match($0, /ab=[ab]$/)) v[substr($0, RSTART + 3, 1)]++
      }
      END {
        printf "a %d\nb %d\n", v["a"], v["b"]
      }'

echo
echo "Businesses signed up, $FROM to $TO"
$COMPOSE exec -T backend python manage.py signup_variants --from "$FROM" --to "$TO"
