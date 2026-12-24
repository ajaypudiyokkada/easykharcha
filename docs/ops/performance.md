# Performance: how the Home screens stay fast

## Why Home was slow
Home asks for `today/`, `alerts/`, `stock/low-stock/`, `stock-items/` and `reports/summary/` at once.
Each of them worked out "stock on hand" one stock item at a time (last count, purchases, wastage, the
sales of every dish that uses it), several hundred to a thousand queries per call, and gunicorn had two
sync workers on one CPU, so quick calls (`orders/open/`) queued behind slow ones.

## What changed
- **One batched calculation** (`stock/on_hand_batch.py`): the figures for every item of a business in
  about nine queries, however many items, dishes or days of sales. `estimated_stock_now`,
  `estimated_stock_bought_only` and `avg_daily_expected_usage` stay for single-item callers and are
  the reference the batch is tested against (`stock/test_on_hand_batch.py`).
- **Gap report** (`counts/gap.py` `GapBatch`): `lines_with_gap` looks everything up once for all lines.
  The per-line path is kept as `lines_with_gap(..., batched=False)` and tested against.
- **Cached for 60 s per business**, keyed by a *stock version*. Any successful API write under
  `/api/v1/businesses/<id>/` bumps the version (`StockVersionMiddleware`), and so do saves of sales,
  purchases, wastage, counts, recipes and stock items (`stock/signals.py`). The 60 s only covers
  writes made outside the API (Django admin, management commands). Production uses the file cache
  (`CACHE_BACKEND`), shared by all workers; a per-process cache would not be.
- **Shared by backend and worker**: the cache directory is the named volume `ek_cache`, mounted at
  `/var/cache/easykharcha` in both containers (`docker-compose.prod.yml`). Without it the worker's
  stock changes (AI menu setup, count-sheet import) only reached the web side when the 60 s expired.
  **One step for AP:** set `CACHE_LOCATION=/var/cache/easykharcha` in `deploy/.env.production` (the
  code default is now that path too, so this only matters if the file still holds the old
  `/tmp/easykharcha_cache`). The directory is created and owned by the app user in the image, and
  holds only cached numbers, no secrets.
- **Indexes** on sales, purchases, count lines and wastage; the stock list's per-item history and
  "used in dishes" lookups are now bulk.
- **Database connections** are kept for 60 s (`DB_CONN_MAX_AGE`, Postgres only) and health-checked.
- **gunicorn**: `--workers 3 --threads 4 --worker-class gthread --timeout 60`.

## Memory (2 GB droplet)
One app process (Django + DRF after a full set of Home calls on 80 items) measures about 110 MB
(`python scripts/perf_endpoints.py`). Three gunicorn workers are therefore about 350 MB, the AI worker
about 110 MB, Postgres a few hundred MB, plus Caddy and the web containers: an estimate of 0.8 to 1.0 GB
in use. Check it after the first deploy with `docker stats --no-stream` and expect the total to stay
well under 2 GB. Threads share a worker's memory, so they add little. Postgres sees at most 12 app
connections (3 workers x 4 threads) with `CONN_MAX_AGE=60`.

## Watching it
Any API request over 800 ms (`SLOW_REQUEST_MS`) is logged to the container log as one JSON line:
`{"event": "slow_request", "method": "GET", "path": "...", "status": 200, "ms": 1200, "queries": 38}`.
Find them with `docker compose logs backend | grep slow_request`. A high `queries` number means a
missing batch or an N+1; a high `ms` with few queries means a slow query or a busy CPU.

`stock/test_endpoint_queries.py` fails if `stock-items/`, `low-stock/`, `alerts/`, `today/`,
`reports/summary/`, `sales/day/` or `sell-items/` take more than a fixed number of queries on a big
business, or grow with the number of items or days.

## Measuring
`python scripts/perf_endpoints.py [items] [dishes] [days]` seeds a throwaway SQLite database
(`stock/perf_seed.py`) and prints time and query count for each Home endpoint, first read and second
read. `PERF_SHOW=1` also lists the most repeated queries. SQLite is faster than production Postgres:
compare runs of the script with each other, not with prod timings.
