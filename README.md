# PlayGraph

[![Tests and security](https://github.com/JakeeUp/playgraph/actions/workflows/security.yml/badge.svg)](https://github.com/JakeeUp/playgraph/actions/workflows/security.yml)

Letterboxd for games, with receipts.

Connect Steam and PlayGraph imports your playtime and achievements. When that
data is available, your review keeps a snapshot of it. Two hundred hours or
twenty minutes, there's some context behind the take.

## Try it

| | Link | What it is |
|---|---|---|
| **Private beta** | [playgraph-beta.fly.dev](https://playgraph-beta.fly.dev/app) | The live site with real accounts. Sign-up is invite-only for now; anyone can browse the catalog. |
| **Mock showcase** | [playgraph-beta.fly.dev/mocktest](https://playgraph-beta.fly.dev/mocktest/) | The full site filled with sample players, reviews and libraries, to show how it looks once it's busy. |
| **Demo** | [jakeeup.github.io/playgraph](https://jakeeup.github.io/playgraph/) | The same sample-data site on GitHub Pages. |

The showcase and the demo are the real front end running on sample data in your
browser, so click around, rate things and write reviews. Nothing you do there is
saved or sent anywhere. Sign-in, Steam sync and the news feed are stand-ins.

> We will buy an official domain soon. Until then, PlayGraph lives at
> playgraph-beta.fly.dev.

I'm building it around that idea: a place to keep your games and reviews
together, with your play history alongside them.

![A PlayGraph library with playtime stats, most played and top genres](docs/screenshots/library.webp)

## What it does

- Steam sign-in, plus PlayGraph accounts through Clerk
- Full library sync in the background, including achievements
- PlayStation trophies and PS4/PS5 hours from your public PSN profile, kept on their own shelf
- Cover art, summaries, release dates and platforms from IGDB
- Playtime by genre, with apps like Wallpaper Engine kept out of your game stats
- Drag half-star ratings, plus verified hours and achievements when available
- Comments, a public feed, and a For You feed ranked by your library and genres
- Likes, reposts, quote reviews and private bookmarks
- Trending games and reviews on Explore, plus players to follow
- Notifications for likes, replies, reposts and follows, kept for 90 days
- Profiles with a game room, and a private Year in Review
- Settings to pause motion, raise contrast, or turn off slash-to-search
- Game pages with community reviews, your review, and shareable links
- Edit or delete your own reviews without changing their original playtime snapshot

| Your games | Reviews and news |
|---|---|
| ![The library grid, with hours and a 100% tag on finished games](docs/screenshots/library-grid.webp) | ![A game page with playtime, achievements and a review](docs/screenshots/game-page.webp) |
| Hours on each game; finished ones get a 100% tag | Your hours and achievements next to the reviews |
| ![Playtime by genre and a top 10 by hours](docs/screenshots/playtime.webp) | ![The reviews feed, with verified hours and a rail of headlines and trends](docs/screenshots/reviews.webp) |
| Where the hours went, by genre and by game | A feed of reviews with verified hours, plus headlines and trends |
| ![Trending games, trending reviews and players to follow](docs/screenshots/explore.webp) | ![Game news on the For you page](docs/screenshots/for-you.webp) |
| Trending this week, and players to follow | Game news from Steam and the big gaming sites |
| ![The PlayStation shelf with hours, trophies and most played](docs/screenshots/psn-library.webp) | ![A PlayStation game page with hours, trophies and IGDB details](docs/screenshots/psn-game.webp) |
| Your PlayStation games, hours and trophies, never mixed with Steam | Trophy breakdown and game details from IGDB |
| ![A profile with a game room: favorites, playing now, completed and want to play](docs/screenshots/game-room.webp) | ![Notifications for likes, replies, reposts and follows](docs/screenshots/notifications.webp) |
| Favorites and shelves on a profile | Likes, replies, reposts and follows, kept for 90 days |
| ![A private Year in Review with hours, ratings and a card to save](docs/screenshots/year-in-review.webp) | ![The reviews feed on a phone](docs/screenshots/reviews-phone.webp) |
| Hours and reviews for the year, private to you | The same feed, with the bottom navigation |

Accessibility settings stay in this browser.

![Accessibility settings for motion, contrast and the search shortcut](docs/screenshots/accessibility.webp)

Sign-in runs through Clerk. Once you're in, the account page lets you connect
Steam. This is the development build; the email address is obscured in the
screenshot.

![The PlayGraph account page, with the email address obscured](docs/screenshots/account.webp)

Existing Steam beta users can connect a PlayGraph sign-in from the account page
and keep their library and reviews. Creating a separate account doesn't transfer
them, and merging two existing accounts isn't supported. The connection flow is
still in local testing.

## How it works

- **Verified hours are frozen.** A review saves the latest synced Steam hours
  and achievement progress available when you publish. Those values come from
  append-only snapshots; editing a review doesn't refresh them.
- **Steam login is checked with Steam.** The server verifies OpenID 2.0
  callbacks with Steam before issuing a session.
- **Syncs run as jobs.** Achievements are one API call per game, so a big
  library takes minutes. `POST /me/sync` queues it on arq and the UI polls.
- **Sessions are checked server-side.** Redis holds revocation and rate-limit
  state. Protected requests fail closed if it's unavailable. Browser writes
  also require a session-bound CSRF token and a matching Origin.
- **Rate limits use a sliding window** in a Lua script, so nobody gets a double
  budget at a window edge.
- **Public reads are cached** with generational invalidation, and concurrent
  misses share one query. Writes invalidate the cache; short TTLs limit stale
  reads if invalidation fails. Private library responses aren't cached.

## Measured

Recorded local development runs: SQLite, 3,000 games, 8,000 reviews and 200
simulated visitors browsing public pages. These are successive optimization
runs, not production capacity estimates. p95 is the response time that 95% of
requests finished within.

| Setup | p95 | Throughput |
|---|---|---|
| Cache off, before the query fix | 49 s | 3.9 req/s |
| Cache off, after the query fix | 94 ms | 82 req/s |
| Cache on, with miss coalescing | 41 ms | 84 req/s |

The changes were storing each title's game/software classification in the
database and having concurrent cache misses share a query. The simulated
visitors pause between requests, so these runs don't establish maximum
throughput. Signed-in traffic and hosted performance still need measurement.

## Stack

FastAPI, SQLAlchemy 2, Alembic, and arq on Redis. SQLite locally; Postgres is the
planned deployment database. The frontend is plain ES modules served by FastAPI,
with no build step.

## Run it locally

Use Python 3.14, the version used in development and CI, and a local or hosted
Redis instance. Run these commands from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

On macOS/Linux, activate with `source .venv/bin/activate` and copy the config
with `cp .env.example .env`. If you already have a `.env`, keep it.

In `.env`, add a [Steam Web API key](https://steamcommunity.com/dev/apikey),
your Redis URL, and a signing secret:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

With the API and worker stopped, apply migrations:

```bash
python -m app.migrations upgrade
```

Start the API:

```bash
python -m uvicorn app.main:app
```

In a second terminal, activate the same environment and start the sync worker:

```bash
python -m arq app.worker.WorkerSettings
```

Open [localhost:8000/app](http://localhost:8000/app). On Windows,
`scripts\dev.bat` starts both processes. Stop each with Ctrl+C in its terminal
before migrating.

PlayGraph accounts are optional. To turn them on, put your Clerk development keys
in `.env.clerk` as `CLERK_PUBLISHABLE_KEY` and `CLERK_SECRET_KEY`, and set
`CLERK_ENABLED=true` in `.env`. Restart the API, then open `/account`.
Keep both environment files out of Git.

### The demo site

The demo is built from `app/static` with a stand-in API and sample data from
`demo/sample_data.py`. It needs nothing beyond Python:

```bash
python demo/build.py _site
python -m http.server -d _site 8800
```

GitHub Pages publishes it from `main` through `.github/workflows/demo.yml`.

### A larger game catalog

The public catalog is separate from player libraries, reviews and verified hours.
After a backed-up migration through `0017_catalog_sync`, an operator can set
`IGDB_CATALOG_SYNC_ENABLED=true` alongside the existing IGDB credentials and
restart the worker. It is off by default and never runs in demo mode.

The single worker imports up to five 500-game pages per minute, using exact
IGDB and Steam identities. Each page commits its metadata and cursor together.
Interrupted jobs resume from that cursor. Existing store conflicts become
review proposals, never automatic merges. No users or activity are fabricated.

After the initial scan, six-hourly windows fetch new and changed eligible games.
The same main-game, remake, remaster, expanded-game and port filters as search
exclude DLC and editions. Metadata is stored locally; images stay on provider
CDNs. SQLite imports stop before free disk space falls below 256 MiB.

```bash
python -m app.catalog_sync --status
python -m app.catalog_sync
```

The second command queues one bounded batch rather than bypassing the worker.
Explore uses title cursors, so browsing can continue past 100,000 games without
raising public offset limits. This does not replace the reviewed store-merge
workflow or remove games when the provider deletes or reclassifies them.
Keep the existing IGDB attribution and commercial-partnership launch gate.

### Catalog moderation

Public discovery excludes restricted and quarantined games. IGDB erotic/adult
labels and restricted pages are hidden. Text matches for pornography, sexual
violence or hateful ideology are quarantined for context review, not declared
proof of promotion. Critical depictions and games about fighting Nazis can be
allowed after review. Anime, romance, LGBTQ themes, nudity and mature ratings
alone are not exclusion rules. See [IGDB's content policy](https://www.igdb.com/content-policy).

Migration 0019 adds policy reasons, review decisions and indexed audit progress.
New game writes are screened; the configured catalog worker audits up to 2,000
existing rows per restriction job, then makes a resumable provider metadata pass
over existing records. Status reports both local progress and the provider cursor.
The provider pass yields after four pages and pauses below 256 MiB free space.
This does not delete games, private library history, verified hours or reviews.
Public game pages, feeds, profiles, trends and game-specific Steam news respect
the exclusion. Hidden games cannot receive new public reviews or interactions.

Operator commands use the configured database. Preview is the default:

```bash
python -m app.catalog_moderation status
python -m app.catalog_moderation scan --limit 500
python -m app.catalog_moderation scan --limit 500 --apply
python -m app.catalog_moderation queue --limit 20 --after 0
python -m app.catalog_moderation queue --status hidden --limit 20
python -m app.catalog_moderation decide --game-id 123 --decision allow --reason "Critical depiction, not promotion"
```

Add `--apply` to save a decision. `hide` confirms exclusion; `reset` removes the
override. Notes and decision dates stay private. Decisions survive metadata
refreshes. Keep Redis running for cache invalidation. Review commands are local
operator tools, not public endpoints. Back up before applying the migration or
running a hosted audit. A clean metadata scan is not human certification: missing
tags, non-English descriptions and image-only content still need reports and
manual review. No automatic system guarantees a catalog is free of this content.
Existing unscanned rows follow the previous policy while the audit catches up.
Initial rollout is not complete until both local and provider passes finish.
If zero exposure is required during that first audit, keep discovery unavailable
for the maintenance window. A saved decision with failed cache refresh must be
repeated after Redis recovers before reopening discovery.

## Testing

- **pytest server tests** check routes, validation, sessions, privacy, jobs and
  database behavior. These include unit and API integration tests.
- **Node module tests** check front-end logic without a browser.
- **Playwright journeys** click through the demo build in real Chromium, with
  fresh storage and sample data. They catch broken navigation, interactions,
  persistence and phone layouts, not real Steam login or provider availability.

pytest runs twice in CI: SQLite, then real Postgres 16 with Redis. SQLite is
used locally and on the current beta; Postgres is a supported deployment option.
Testing both caught [feed ages being relabeled as UTC instead of converted
across daylight saving](https://github.com/JakeeUp/playgraph/commit/7bc6fcc02c2d0bada396640ffd8ade18edb9e6a8)
and [NUL characters that Postgres cannot store](https://github.com/JakeeUp/playgraph/commit/4a7ad65ef56902ca0d695d75897d970649e9274d).
The Postgres run sets `PGTZ=EST5` for a fixed UTC-5 database session. A separate
regression checks the daylight-saving fold. Psycopg returns UTC on hosts without
an `EST5` timezone entry; that driver-level coverage gap remains open.

CI pins actions to full commit SHAs, grants `contents: read`, and runs
`pip-audit` against PyPI and OSV plus Bandit. Weekly CI and Dependabot also run.

```bash
python -m pip install -r requirements-dev.lock -r requirements-e2e.txt
python -m playwright install chromium
python -m pytest -q --cov=app --cov-report=term-missing --cov-report=xml
node --test tests/*.mjs
python -m pytest e2e -q -m "not backend"
```

SQLite line coverage for `app/`: **90.68%** (local run, 2026-11-27).
CI prints missing lines and uploads `coverage.xml`, with no failure threshold.
For Locust, install `requirements-loadtest.txt`, start an isolated local Redis,
then run `python loadtest/ci_check.py`. It uses temporary SQLite and 20 synthetic
games, 9 players and 36 reviews, not live data or the larger benchmark above.
The 50-user, 35-second check fails on request errors, missing samples or any
public route p95 above **1,410 ms**: 3 times the worst of 470, 150 and 150 ms locally.
Failed browser tests retain screenshots and traces under `test-results/`.
Open one with `python -m playwright show-trace path/to/trace.zip`.
CI also runs one `backend` browser journey against real FastAPI, migrated
Postgres and Redis: browse the public catalog, search, then open a game.

## Status

Personal project, actively being built. It runs as an invite-only private
beta on Fly.io, with daily encrypted off-site backups. The public catalog is
being imported from IGDB in the background.

Next up is real-account acceptance on the beta (Steam sign-in and sync,
privacy and blocks, a real phone), an official domain, and then opening
sign-up more widely.

No license yet, so all rights reserved for now.
