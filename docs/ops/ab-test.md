# Landing page A/B test

When the split is on, half of the visitors to https://easykharcha.com/ see the new page (variant B, `landing/b/`) and half see the current one (A), chosen from address + browser so a visitor keeps the same page, with no cookies. Both pages send "Start free" to the app signup with `?v=a` or `?v=b`; the signup stores that on the business (`signup_variant`, visible and filterable in the admin business list). Direct visits to `/b/` still work and are marked noindex.

**Kill switch:** `AB_SPLIT` in `docker-compose.prod.yml` (the landing service; it can also be set in `deploy/.env.production`). `off` (the default) sends everyone to A, `on` splits 50/50. Change it and run `./deploy.sh`; nothing else changes.

**Results:** `deploy/ab_report.sh 2026-12-01 2026-12-31` prints page views per variant (landing access log, `/` only) and businesses signed up per variant. It is read-only. Page views count requests, not people, and bots are not filtered out.
