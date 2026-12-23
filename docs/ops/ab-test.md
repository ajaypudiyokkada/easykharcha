# Landing page A/B test

Two landing pages, named by the letter their sign-ups are tagged with:

- **B** is the home page, `landing/index.html`, served at https://easykharcha.com/ (the new page). Its "Start free" goes to the app signup with `?v=b`.
- **A** is the previous page, `landing/b/index.html`, served at https://easykharcha.com/b/ (marked noindex) and, while the split is on, to half of the visitors to `/`. Its "Start free" goes to the signup with `?v=a`.

The signup stores the tag on the business (`signup_variant`, visible and filterable in the admin business list), so results stay comparable across the swap. Images live in `landing/img/`, shared favicons and logos in `landing/assets/`; both pages use root paths (`/img/...`, `/assets/...`).

**Kill switch:** `AB_SPLIT` in `docker-compose.prod.yml` (the landing service; it can also be set in `deploy/.env.production`). `off` (the default) sends everyone to the home page (B), `on` splits 50/50 between B and A, chosen from address + browser so a visitor keeps the same page, with no cookies. Change it and run `./deploy.sh`; nothing else changes.

**Results:** `deploy/ab_report.sh 2026-12-01 2026-12-31` prints page views per variant (landing access log, `/` only: `ab=b` is the home page, `ab=a` is A served at `/`; direct visits to `/b/` are not counted) and businesses signed up per variant. It is read-only. Page views count requests, not people, and bots are not filtered out.

**Check after a change:** `node scripts/check_landing.mjs` (every local image, favicon and asset the two pages reference exists, the buttons point at the app, A's localhost defaults are only in `b/index.html`).
