# KumbhRaksha

**A simulated-data crowd-safety prototype for a Kumbh Mela setting.**

KumbhRaksha combines a zone map, a deterministic crowd simulator, density-based risk bands, a short-horizon threshold estimate, adjacent-zone suggestions, chat, SOS incident logging and text-only lost-and-found matching. The browser dashboard must always be read as a demo: counts and facility records are labelled simulated/demo data. It is not connected to live crowd sensors or emergency dispatch.

## Current demo status

- Six sample zones load from `data/zones.geojson` with multilingual aliases validated from `data/zone_aliases.json`; eight sample facilities load from `data/facilities.json`. Missing required data files fail clearly at startup.
- The backend serves FastAPI REST endpoints and an SSE stream (`data_source`: `"sim"` or `"live"`, with optional operator live telemetry override via `POST /telemetry`). The React/Leaflet frontend renders the dashboard, chat simulator, lost-and-found portal, and authenticated operator console (`/operator`).
- Telegram long polling is optional. Logs redact user text, raw chat IDs (replaced by an 8-character SHA-256 `anon()` reference), usernames, coordinates, and `httpx`/`telegram` URLs.
- Opted-in zone subscriptions store consent cleanly, persist across web and Telegram, enforce per-user cooldown (`ALERT_COOLDOWN_MINUTES`), and deliver alerts on orange/red escalation or `< 10` sim-min forecasts.
- Lost-and-found normalizes EN/Hinglish/Hindi colour & garment synonyms, enforces `MATCH_THRESHOLD = 0.6`, `clothing_match > 0`, and gender compatibility, generates claim tokens (`X-Claim-Token`), stores bidirectional `MatchCandidate` rows, and requires operator verification (`X-Operator-Key`) before confirming matches.
- Public routes redact incident coordinates (`GET /incidents/summary` and redacted SSE incident payloads); operator routes (`/incidents`, `/reports`, `/matches/candidates`, `/telemetry`, and `/sim/*` unless `DEMO_MODE=true`) fail closed (`503` when `OPERATOR_API_KEY` is unset, `401` on bad keys).
- Simulator state, chat sessions (2 h TTL, 10k LRU), and in-memory rate limits remain single-process; sample zones/facilities and thresholds (`1.0 / 2.5 / 4.0` p/m²) are prototype assumptions rather than field-validated pedestrian routing.
- See [`docs/TECHNICAL_DESIGN.md`](docs/TECHNICAL_DESIGN.md) and [`docs/SAMPLE_DATA_AND_TESTS.md`](docs/SAMPLE_DATA_AND_TESTS.md) for architecture and test details.

## Requirements

- Python with `pip` (the backend dependencies are pinned in `backend/requirements.txt`).
- Node.js and npm (the frontend lockfile is `frontend/package-lock.json`).
- For map tiles, a browser connection to the configured OpenStreetMap tile service. Zone polygons and application controls are local data; base-map tiles are fetched by the browser.

## Setup and run

### 1. Configure the backend

From the repository root, copy the example environment file and edit it if needed. Keep secrets out of Git. Leave the Telegram and Gemini keys empty for a local web-only demo.

**Windows PowerShell**

```powershell
Copy-Item .env.example .env
Set-Location backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**macOS / Linux**

```bash
cp .env.example .env
cd backend
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The first start creates SQLite tables and seeds zones/facilities from the files under `data/`. The default database URL is relative to the process working directory; when running the backend from `backend/`, the default database file is `backend/kumbh.db`. Keep the same working directory and `DATABASE_URL` when resetting the database. The app currently warns and starts with empty geography if a required file is missing; this behavior should be made a startup validation error before real use.

### 2. Start the frontend

In a second terminal, from the repository root:

```powershell
Set-Location frontend
npm ci
npm run dev -- --host 127.0.0.1
```

The equivalent commands work in a macOS/Linux shell after `cd frontend`. In development, `VITE_API_URL` defaults to `http://localhost:8000`; leave it unset for the local backend. `frontend/.env.example` is for deployments that use a separate backend URL; replace its example URL before using it.

Open:

- Dashboard: <http://127.0.0.1:5173/>
- Chat simulator: <http://127.0.0.1:5173/chat>
- Lost and found: <http://127.0.0.1:5173/lost-found>
- Operator console: <http://127.0.0.1:5173/operator>
- FastAPI interactive docs: <http://127.0.0.1:8000/docs>
- Health check: <http://127.0.0.1:8000/health>

### Optional reload mode

For code development, add `--reload` to the Uvicorn command. If the reload subprocess fails on your Python/Windows combination, run the single-process command above and restart it after code edits.

## Environment variables

Values are read from the process environment and `.env` files. The backend loads a root `.env` or `backend/.env`. Never commit either file.

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `sqlite+aiosqlite:///./kumbh.db` | Async SQLAlchemy database URL. Relative SQLite paths resolve from the process working directory. |
| `OPERATOR_API_KEY` | empty (closed: returns `503`) | Shared secret (`X-Operator-Key`) required for `/incidents`, `/reports`, `/matches/candidates`, `/matches/{id}/confirm`, `/telemetry`, `/operator`, and `/sim/*` (when `DEMO_MODE=false`). |
| `DEMO_MODE` | `false` | When `true`, exposes public scenario selector/reset controls on `/` and allows `/sim/scenario` & `/sim/reset` without `OPERATOR_API_KEY`. |
| `CORS_ORIGINS` | `http://localhost:5173` | Comma-separated list of allowed browser origins (`allow_credentials=False`). |
| `SIM_TICK_SECONDS` | `5` | Simulator wall-clock tick interval in seconds (each tick advances `1.0` simulated minute). |
| `ALERT_COOLDOWN_MINUTES` | `10` | Per-user cooldown window in minutes for proactive subscription alerts. |
| `GEMINI_API_KEY` | empty | Optional intent-classification fallback via `google-genai`. Keyword rules work end-to-end without it. |
| `TELEGRAM_BOT_TOKEN` | empty | Optional Telegram long-polling adapter (`getUpdates`). No webhook secret or public tunnel is used. |
| `DASHBOARD_URL` | project default | URL inserted into Telegram website replies. Set it to the actual public frontend URL only for a deployment. |
| `VITE_API_URL` | `http://localhost:8000` in Vite dev | Frontend API base URL. Usually leave unset locally. |

Risk thresholds are currently configured in `backend/app/config.py`: green below 1.0, yellow from 1.0 to below 2.5, orange from 2.5 to below 4.0, and red at 4.0 people/m². These are prototype assumptions, not validated operational limits.

## Demo workflow

1. Open the dashboard and confirm the **SIMULATED DATA** badge is visible.
2. Select `peak_snan_morning` or `evening_aarti`; watch the six sample zone states update.
3. Select a polygon to inspect count, density, level, forecast estimate and adjacent-zone suggestion.
4. Open Chat and ask for a zone's crowd status or diversion suggestion.
5. Use the Lost & Found page with text-only sample reports.
6. For SOS, use `POST /sos` in FastAPI docs with a valid sample location from `data/facilities.json`; the dashboard polls incidents and displays the incident. This logs a demo incident; it does not dispatch responders.
7. Reset the simulator with the dashboard control or `POST /sim/reset`.

Do not present the adjacency suggestion as a verified pedestrian route, the forecast as a stampede prediction, or sample facilities as confirmed/available services.

## Sample data and tests

- Geography and demo facilities: [`data/README.md`](data/README.md), [`data/zones.geojson`](data/zones.geojson), [`data/facilities.json`](data/facilities.json).
- Test modules and the cases they cover: [`docs/SAMPLE_DATA_AND_TESTS.md`](docs/SAMPLE_DATA_AND_TESTS.md).
- Run backend tests from `backend/`:

```powershell
python -m pytest -v
```

For a frontend production bundle, run `npm run build` and `npm run lint` from `frontend/`.

### Packaging / container builds

`.dockerignore` excludes `.venv`, `__pycache__`, `dist`, `*.db`, and `.env` (along with `node_modules` and pytest caches). Keep those excluded from any zip archive or container image you distribute.

## Reset and purge

For a local demo database, run the reset script with the backend as the current directory so the default relative database URL points to the same file as Uvicorn:

```powershell
# From backend/; this drops and recreates all database tables.
python ..\scripts\reset_seed.py
```

The reset is destructive to local database contents. `scripts/purge_after_mela.py` deletes rows from the lost-report, incident and subscription tables; it is a manual script, not a scheduled retention service, and does not erase backups, logs or in-memory chat sessions.

## Project documents

- [`docs/TECHNICAL_DESIGN.md`](docs/TECHNICAL_DESIGN.md) — current architecture, data flow, APIs and limitations.
- [`docs/SAMPLE_DATA_AND_TESTS.md`](docs/SAMPLE_DATA_AND_TESTS.md) — sample-data inventory and test-case index.
- [`docs/BLUEPRINT.md`](docs/BLUEPRINT.md) — target technical specification.
- [`docs/HACKATHON_SUBMISSION_REPORT.md`](docs/HACKATHON_SUBMISSION_REPORT.md) — portal answers, seven-slide plan, edge cases and implementation roadmap.

## Map/data attribution and license

The frontend displays OpenStreetMap attribution for the map tiles. The project data notes identify the zone polygons as traced from OpenStreetMap; confirm exact source/provenance and license obligations before redistribution. See [OpenStreetMap copyright and attribution](https://www.openstreetmap.org/copyright).

The project is released under the MIT License; see [`LICENSE`](LICENSE). Review third-party data and dependency licenses separately.
