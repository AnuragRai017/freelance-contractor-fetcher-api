# Freelance Contractor Fetcher API

A FastAPI service that aggregates freelance and contractor roles from public, **no-login** job APIs and RSS feeds in batches of **50 roles**, scheduled to run **3 times a day, every day**.

## Features

- **No-login public sources**:
  - **RemoteOK** (`public_api`) — remote tech & contract/freelance listings
  - **Remotive** (`public_api`) — remote contract/freelance/part-time listings
  - **Arbeitnow** (`public_api`) — Europe/global remote & contract roles
  - **Jobicy** (`public_api`) — remote job listings filtered for contract/freelance
  - **We Work Remotely** (`public_rss`) — public RSS feed filtered for contract/freelance
  - **Hacker News** (`public_api` via Algolia) — recent "Who is hiring?" / "Seeking freelancer" contract posts
  - **The Muse** (`public_api`) — public listings filtered for contract/consulting roles
- **Compliant connectors for gated platforms**:
  - **LinkedIn**, **Fiverr**, and **Upwork** actively restrict unauthenticated automated scraping via login walls, OAuth requirements, or bot protection. This API **never bypasses logins, CAPTCHAs, or access controls**. Instead, `linkedin_public`, `fiverr_public`, and `upwork_public` are registered as clean extension adapters that transparently report `status: "gated"` until an official API token or approved feed is configured.
- **Batching & deduplication**:
  - Fetches enabled sources concurrently and interleaves results **round-robin** so every healthy source is represented in each batch.
  - Saves up to **`BATCH_SIZE=50`** new unique roles per batch into SQLite, skipping duplicates by `(source, external_id)` and URL/title/company SHA-256 hash.
- **Daily scheduler**:
  - Uses `APScheduler` to trigger batches **3 times daily** (`08:00`, `14:00`, `20:00` by default, configurable via `.env`).

## Quick Start

```bash
cd freelance-fetcher-api
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload
```

Interactive Swagger docs are served at `http://127.0.0.1:8000/docs`.

## Configuration (`.env`)

| Variable | Default | Description |
| --- | --- | --- |
| `DATABASE_PATH` | `data/freelance_roles.db` | SQLite database file path |
| `BATCH_SIZE` | `50` | Target number of new roles saved per batch |
| `SCHEDULE_TIMES` | `08:00,14:00,20:00` | Daily run times (`HH:MM`, comma-separated) |
| `SCHEDULE_TIMEZONE` | `UTC` | Timezone for scheduled runs (e.g. `Asia/Kolkata`) |
| `SCHEDULER_ENABLED` | `true` | Enable/disable automatic 3x daily scheduler |
| `FETCH_ON_STARTUP` | `false` | Optionally run one batch on startup if DB is empty |
| `ENABLED_SOURCES` | all registered | Comma-separated adapter names |

## API Endpoints

- `GET /health` — Service health, stored totals, and next 3 scheduled run times
- `GET /stats` — Counts broken down by source and engagement type
- `GET /sources` — List all registered adapters, modes, and enabled status
- `GET /schedule` — Current scheduler configuration and upcoming run times
- `POST /batches/run?batch_size=50&sources=...` — Trigger a batch fetch immediately
- `GET /batches` — List recent batch runs and per-source diagnostics
- `GET /batches/{batch_id}` — Detailed report for a single batch
- `GET /roles?limit=50&offset=0&source=...&engagement_type=...&q=...&remote_only=true` — Query fetched roles
- `GET /roles/{role_id}` — Full details for a single fetched role

## GitHub Actions (3× Daily Auto-Fetch & JSON Storage)

This repository includes [`.github/workflows/fetch-roles.yml`](.github/workflows/fetch-roles.yml), which runs automatically **3 times a day, every day** (`0 8,14,20 * * *` UTC — `13:30`, `19:30`, and `01:30` IST) and can also be triggered manually via **Actions → Fetch Freelance Contractor Roles → Run workflow**.

Each run executes [`scripts/fetch_to_json.py`](scripts/fetch_to_json.py), which deduplicates against existing data and commits updated JSON files directly back to the repository:

- `data/roles.json` — Master deduplicated list of all fetched roles (`updated_at`, `total_roles`, `roles`)
- `data/latest_batch.json` — Most recent batch summary and the new roles saved in that run
- `data/batches.json` — History of batch runs with per-source status and timing diagnostics

You can also run the JSON export locally:

```bash
source .venv/bin/activate
python scripts/fetch_to_json.py
```

## Run Tests

```bash
source .venv/bin/activate
pytest -v
```
